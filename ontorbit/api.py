from contextlib import asynccontextmanager
from pathlib import Path
import threading
from typing import Annotated, Literal
from urllib.parse import urlsplit, quote

from fastapi import FastAPI, File, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import answers, facts, graph, model_service, ontology
from .contracts.common import Contract
from .contracts.model import ModelDefinition
from .db import connect, current_model, data_dir, initialize, queue, uid, workspace
from .errors import DomainError
from .knowledge import library, objects, search
from .worker import retire_evidence, worker


@asynccontextmanager
async def lifespan(app):
    data_dir().mkdir(parents=True, exist_ok=True)
    initialize()
    objects.check()
    library.migrate_revisions()
    graph.initialize()
    search.ensure()
    stop = threading.Event()
    thread = threading.Thread(target=worker, args=(stop,), daemon=True, name="knowledge-worker")
    thread.start()
    yield
    stop.set()
    thread.join(timeout=4)
    graph.driver().close()
    graph.driver.cache_clear()


app = FastAPI(title="Ontorbit Community", lifespan=lifespan)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "[::1]"])


@app.middleware("http")
async def local_writes(request: Request, call_next):
    origin = request.headers.get("origin")
    if (
        request.method not in {"GET", "HEAD", "OPTIONS"}
        and origin
        and (
            urlsplit(origin).netloc != request.headers.get("host")
            or urlsplit(origin).scheme != request.url.scheme
        )
    ):
        return JSONResponse({"detail": "请从本机知识库页面执行此操作。"}, status_code=403)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.exception_handler(DomainError)
async def domain_error(_request, exc):
    return JSONResponse({"detail": exc.detail, "code": exc.code}, status_code=exc.status)


@app.exception_handler(RequestValidationError)
async def validation_error(_request, exc):
    return JSONResponse(
        {"detail": "；".join(".".join(map(str, e["loc"][1:])) + " " + e["msg"] for e in exc.errors())},
        status_code=422,
    )


@app.get("/api/health")
def health():
    with connect() as db:
        db.execute("SELECT 1")
    search.request("HEAD", "")
    objects.check()
    with graph.session() as conn:
        conn.run("RETURN 1").consume()
    return {
        "postgres": "ready",
        "opensearch": "ready",
        "neo4j": "ready",
        "s3": "ready",
        "bucket": objects.bucket(),
    }


@app.get("/api/settings")
def get_settings():
    with connect() as db:
        return model_service.public(workspace(db))


@app.put("/api/settings")
def update_settings(form: model_service.Settings):
    with connect() as db:
        old = workspace(db, lock=True)
        new = model_service.save(db, old, form)
        if new["auto_extract"]:
            version = current_model(db)["version"]
            if not old["auto_extract"] or (old["model"], old["base_url"]) != (
                new["model"],
                new["base_url"],
            ):
                ontology.queue_current(db, version)
            elif new["secret"] != old["secret"]:
                interrupted = db.execute(
                    """SELECT j.revision_id FROM jobs j JOIN documents d ON d.active=j.revision_id
                    WHERE NOT d.archived AND j.kind='facts' AND j.version=%s AND j.status IN ('failed','running')""",
                    (version,),
                ).fetchall()
                for job in interrupted:
                    queue(db, job["revision_id"], "facts", version)
        return model_service.public(new)


@app.get("/api/ontology")
def get_ontology():
    with connect() as db:
        return current_model(db)


@app.get("/api/ontology/versions")
def model_versions():
    with connect() as db:
        return db.execute("SELECT version,created_at FROM ontology ORDER BY version DESC").fetchall()


@app.put("/api/ontology")
def publish_ontology(form: ontology.Draft):
    return ontology.publish(form)


@app.post("/api/ontology/validate")
def validate_definition(form: ModelDefinition):
    with connect() as db:
        ontology.check_reserved_field(current_model(db)["definition"], form)
    return form.model_dump(mode="json", exclude_defaults=True)


@app.post("/api/ontology/assist")
def design_ontology(form: ontology.Assistant):
    return ontology.assist(form)


@app.get("/api/documents")
def documents():
    with connect() as db:
        return db.execute("""SELECT d.id,d.name,d.active,d.latest,r.number,r.filename,r.size,r.created_at,
                       (SELECT number FROM revisions WHERE id=d.active) AS active_number,
                       j.status,j.detail,(SELECT count(*) FROM passages p WHERE p.revision_id=d.active) AS passages
                FROM documents d JOIN revisions r ON r.id=d.latest JOIN jobs j ON j.revision_id=r.id AND j.kind='index'
                WHERE NOT d.archived ORDER BY r.created_at DESC""").fetchall()


def upload(file, document=None):
    name = Path((file.filename or "").replace("\\", "/")).name.strip()
    if not name or len(name) > 250 or Path(name).suffix.lower() not in library.FORMATS:
        raise DomainError("unsupported", "请选择 PDF、DOCX、Markdown 或 TXT 文件。", 415)
    content = file.file.read(library.UPLOAD_LIMIT + 1)
    if not content or len(content) > library.UPLOAD_LIMIT:
        raise DomainError("size", "文件须为 1 字节到 24 MiB。", 413)
    with connect() as db:
        workspace(db, lock=True)
        if document:
            existing = db.execute(
                "SELECT id FROM documents WHERE id=%s AND NOT archived FOR UPDATE", (document,)
            ).fetchone()
            if not existing:
                raise DomainError("missing_doc", "资料不存在或已归档。", 404)
        else:
            document = uid()
            db.execute("INSERT INTO documents(id,name) VALUES (%s,%s)", (document, name))
        revision = uid()
        key = objects.put("originals", revision, content, "application/octet-stream")
        db.execute(
            """INSERT INTO revisions(id,document_id,number,filename,object_key,size)
                     SELECT %s,%s,COALESCE(max(number),0)+1,%s,%s,%s FROM revisions WHERE document_id=%s""",
            (revision, document, name, key, len(content), document),
        )
        db.execute("UPDATE documents SET latest=%s WHERE id=%s", (revision, document))
        queue(db, revision, "index")
    return {"id": document, "revision_id": revision, "status": "queued"}


@app.post("/api/documents", status_code=202)
def create_document(file: Annotated[UploadFile, File()]):
    return upload(file)


@app.post("/api/documents/{document}/versions", status_code=202)
def replace_document(document: str, file: Annotated[UploadFile, File()]):
    return upload(file, document)


@app.get("/api/documents/{document}/versions")
def document_versions(document: str):
    with connect() as db:
        return db.execute(
            """SELECT r.id,r.number,r.filename,r.created_at,j.status,(r.id=d.active AND NOT d.archived) AS current
            FROM revisions r JOIN documents d ON d.id=r.document_id JOIN jobs j ON j.revision_id=r.id AND j.kind='index'
            WHERE d.id=%s ORDER BY r.number DESC""",
            (document,),
        ).fetchall()


@app.post("/api/documents/{document}/reindex", status_code=202)
def reindex(document: str):
    with connect() as db:
        doc = db.execute(
            "SELECT latest FROM documents WHERE id=%s AND NOT archived FOR UPDATE", (document,)
        ).fetchone()
        if not doc:
            raise DomainError("missing_doc", "资料不存在或已归档。", 404)
        queue(db, doc["latest"], "index")
        return {"revision_id": doc["latest"], "status": "queued"}


@app.delete("/api/documents/{document}")
def archive_document(document: str):
    with connect() as db:
        workspace(db, lock=True)
        doc = db.execute(
            "UPDATE documents SET archived=true WHERE id=%s AND NOT archived RETURNING active", (document,)
        ).fetchone()
        if not doc:
            raise DomainError("missing_doc", "资料不存在或已归档。", 404)
        if doc["active"]:
            retire_evidence(db, doc["active"])
        return {"archived": True}


@app.get("/api/revisions/{revision}")
def reading(revision: str):
    with connect() as db:
        row = db.execute(
            """SELECT r.id,r.filename,r.number,r.document_id,(d.active=r.id AND NOT d.archived) AS current
                          FROM revisions r JOIN documents d ON d.id=r.document_id WHERE r.id=%s""",
            (revision,),
        ).fetchone()
        if not row:
            raise DomainError("revision_missing", "找不到资料版本。", 404)
        units = db.execute(
            "SELECT id,page,section,label FROM passages WHERE revision_id=%s ORDER BY page", (revision,)
        ).fetchall()
    tree = library.reader(revision).get_document_structure(revision) if units else []
    return {**row, "tree": tree, "units": units}


@app.get("/api/revisions/{revision}/original")
def original(revision: str):
    with connect() as db:
        row = db.execute("SELECT filename,object_key FROM revisions WHERE id=%s", (revision,)).fetchone()
        if not row:
            raise DomainError("revision_missing", "找不到这个版本的原件。", 404)
        return Response(
            objects.get(row["object_key"]),
            media_type="application/octet-stream",
            headers={
                "Content-Disposition": "attachment; filename*=UTF-8''" + quote(row["filename"], safe="")
            },
        )


@app.get("/api/sources/{unit}")
def read_source(unit: str):
    with connect() as db:
        return search.source(db, unit)


@app.get("/api/search")
def search_library(q: Annotated[str, Query(min_length=1, max_length=1000)], document: str | None = None):
    with connect() as db:
        return search.find(db, q, document)


@app.get("/api/jobs")
def job_list():
    with connect() as db:
        return db.execute("""SELECT j.*,r.filename,r.number FROM jobs j JOIN revisions r ON r.id=j.revision_id
                            ORDER BY j.updated_at DESC,j.id DESC LIMIT 100""").fetchall()


@app.post("/api/jobs/{job}/retry", status_code=202)
def retry(job: int):
    with connect() as db:
        row = db.execute(
            """UPDATE jobs SET status='queued',detail='',updated_at=now()
                           WHERE id=%s AND status='failed' RETURNING id,status""",
            (job,),
        ).fetchone()
        if not row:
            raise DomainError("not_failed", "仅失败的任务可以重试。")
        return row


@app.get("/api/facts")
def list_facts():
    with connect() as db:
        return [facts.display(r) for r in db.execute(facts.FACT_SQL + " ORDER BY f.created_at DESC, f.id")]


class ManualCandidate(facts.Candidate):
    version: int


@app.post("/api/facts", status_code=201)
def add_candidate(form: ManualCandidate):
    with connect() as db:
        workspace(db, lock=True)
        model = current_model(db)
        row = search.source(db, form.unit_id)
        if model["version"] != form.version or not row["current"]:
            raise DomainError("stale", "资料或本体已更新，请核对当前版本。")
        candidate = facts.grounded(
            ModelDefinition.model_validate(model["definition"]), row, form.model_dump(exclude={"version"})
        )
        return {"id": facts.insert(db, form.version, candidate, "manual")}


@app.get("/api/facts/{fid}/preview")
def preview_fact(fid: str):
    with connect() as db:
        return facts.preview(db, fid)


class Decision(Contract):
    action: Literal["accept", "reject"]
    expected_current_ids: list[str] = Field(default_factory=list)


@app.post("/api/facts/{fid}/decision")
def review_fact(fid: str, form: Decision):
    with connect() as db:
        return facts.decide(db, fid, form.action, form.expected_current_ids)


class Question(Contract):
    question: str = Field(min_length=1, max_length=1000, pattern=r"\S")
    conversation_id: str | None = None
    deep: bool = False
    graph_paths: bool = False


@app.post("/api/ask")
def ask(form: Question):
    return answers.ask(form.question.strip(), form.conversation_id, form.deep, form.graph_paths)


@app.get("/api/graph/entities")
def graph_entities(q: Annotated[str, Query(max_length=250)] = ""):
    return graph.entities(q)


@app.get("/api/graph/entities/{entity}")
def graph_entity(
    entity: str,
    hops: Annotated[int, Query(ge=1, le=4)] = 2,
    direction: Literal["out", "in", "both"] = "both",
    target: str | None = None,
):
    return graph.explore(entity, hops, direction, target)


@app.get("/api/conversations")
def conversations():
    with connect() as db:
        return db.execute("""SELECT c.id,c.title,max(t.created_at) AS updated_at FROM conversations c
                            JOIN turns t ON c.id=t.conversation_id GROUP BY c.id ORDER BY updated_at DESC""").fetchall()


@app.get("/api/conversations/{conversation}")
def conversation_turns(conversation: str):
    with connect() as db:
        return db.execute(
            "SELECT question,answer,created_at FROM turns WHERE conversation_id=%s ORDER BY id",
            (conversation,),
        ).fetchall()


site = Path(__file__).resolve().parent.parent / "web" / "dist"
if site.is_dir():
    app.mount("/", StaticFiles(directory=site, html=True), name="workbench")
