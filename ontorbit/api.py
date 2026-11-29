import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import quote, urlsplit

from fastapi import FastAPI, File, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import answers, facts, graph, maintenance, model_service, ontology
from .contracts.common import Contract
from .contracts.model import ModelDefinition
from .db import connect, current_model, data_dir, initialize, queue, workspace
from .errors import DomainError
from .knowledge import library, objects, ocr, search, vectors
from .worker import worker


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
        services_changed = any(
            model_service.route(old, stage) != model_service.route(new, stage)
            for stage in ("embedding", "pageindex_index")
        )
        ocr_changed = (
            old["services"].get("ocr") or {"protocol": "bundled", "base_url": "", "secret": ""}
        ) != new["services"].get("ocr", {"protocol": "bundled", "base_url": "", "secret": ""})
        if services_changed or ocr_changed:
            for doc in db.execute("SELECT latest FROM documents WHERE NOT archived AND latest IS NOT NULL"):
                queue(db, doc["latest"], "index", trigger="settings_changed")
        if new["auto_extract"] and (
            not old["auto_extract"]
            or model_service.route(old, "ontology_fact_extraction")
            != model_service.route(new, "ontology_fact_extraction")
        ):
            maintenance.trigger(db, "settings_changed")
        return model_service.public(new)


@app.post("/api/settings/test/{stage}")
def test_service(stage: Literal["chat", "embedding", "ocr"]):
    import httpx

    with connect() as db:
        settings = workspace(db)
    if stage == "embedding":
        data = vectors.encode(settings, ["Ontorbit 服务检查"])
        return {"detail": f"已取得 {len(data[0])} 维真实向量"}
    if stage == "ocr":
        protocol, base, headers = ocr.service(settings)
        try:
            with httpx.Client(timeout=12, trust_env=False, headers=headers) as client:
                response = client.get(base + ("/health" if protocol == "bundled" else "/v1/health"))
                response.raise_for_status()
                result = response.json()
                healthy = (
                    result.get("engine") == "tesseract"
                    if protocol == "bundled"
                    else result.get("status") == "healthy"
                )
                if not healthy:
                    raise ValueError
        except (httpx.HTTPError, ValueError):
            raise DomainError("ocr_offline", "OCR 健康检查失败，请检查地址和凭据。", 502) from None
        return {"detail": f"{protocol} 服务健康；上传扫描件后会显示实际识别页数"}
    result = model_service.complete(settings, '请输出 {"ready":true}', "测试", stage="answer")
    if result.get("ready") is not True:
        raise DomainError("invalid_model_reply", "模型未返回预期的测试结果。", 502)
    return {"detail": "对话模型已返回有效回复"}


class TriggerInput(Contract):
    kind: Literal["dialogue", "business_event", "webhook", "gap_fill", "inspection"]
    text: str = Field(default="", max_length=12000)
    delivery_key: str | None = Field(default=None, min_length=1, max_length=200)


@app.post("/api/maintenance/triggers")
def trigger_maintenance(form: TriggerInput):
    with connect() as db:
        if form.kind in {"gap_fill", "inspection"}:
            if form.kind == "gap_fill" and not maintenance.options(workspace(db))["auto_fill_gaps"]:
                raise DomainError("gap_fill_disabled", "缺项补证已关闭。", 409)
            return maintenance.inspect(db, fill=form.kind == "gap_fill")
        if not form.text.strip() or (form.kind == "webhook" and not form.delivery_key):
            raise DomainError("trigger_input", "需提供原文陈述，Webhook 还需提供稳定的投递编号。", 422)
        return maintenance.statement(db, form.kind, form.text, form.delivery_key)


@app.get("/api/maintenance")
def maintenance_status():
    with connect() as db:
        return db.execute(
            "SELECT last_check,next_check,checked_at FROM maintenance_clock WHERE id=1"
        ).fetchone()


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


@app.post("/api/ontology/suggestions/lookup")
def lookup_suggestion(form: ontology.ReferenceDraft):
    with connect() as db:
        return ontology.suggestion(db, form)


@app.post("/api/ontology/assist")
def design_ontology(form: ontology.Assistant):
    return ontology.assist(form)


@app.get("/api/documents")
def documents():
    with connect() as db:
        settings = workspace(db)
        rows = db.execute("""SELECT d.id,d.name,d.active,d.latest,r.number,r.filename,r.size,r.created_at,r.processing,
               (SELECT number FROM revisions WHERE id=d.active) AS active_number,
               j.status AS index_status,j.detail AS index_detail,f.status AS facts_status,f.detail AS facts_detail,
               (SELECT count(*) FROM passages p WHERE p.revision_id=d.active) AS passages,
               (SELECT count(*) FROM facts x JOIN passages p ON x.unit_id=p.id WHERE p.revision_id=r.id
                   AND x.status IN ('candidate','accepted')) AS fact_count
            FROM documents d JOIN revisions r ON r.id=d.latest JOIN jobs j ON j.revision_id=r.id AND j.kind='index'
            LEFT JOIN jobs f ON f.revision_id=r.id AND f.kind='facts' AND f.version=(SELECT max(version) FROM ontology)
            WHERE NOT d.archived ORDER BY r.created_at DESC""").fetchall()
        for row in rows:
            status, detail = row["index_status"], row["index_detail"]
            if status == "done":
                status, detail = (
                    row["facts_status"] or "partial",
                    row["facts_detail"]
                    or {
                        "queued": "已索引，等待事实抽取",
                        "running": "正在按已发布本体核对原文并抽取候选",
                    }.get(row["facts_status"], "事实自动抽取未运行"),
                )
                if status == "done" and detail in {"已跳过旧任务", "资料、本体或设置已更新"}:
                    status = "partial"
                if status == "done":
                    gaps = []
                    if not row["processing"].get("vectors") or row["processing"].get(
                        "vector_profile"
                    ) != vectors.profile(settings):
                        gaps.append("嵌入索引")
                    if not model_service.route(settings, "ontology_fact_extraction")["model"]:
                        gaps.append("AI 事实抽取")
                    if gaps:
                        status, detail = "partial", "尚未完成" + "、".join(gaps) + "。可在设置中配置服务。"
                    elif not row["fact_count"]:
                        status, detail = "needs_ontology", detail + "。可据此资料构建或调整本体。"
            row.update(status=status, detail=detail)
            row["processing"].pop("directory_route", None)
        return rows


def upload(file, document=None):
    name = Path((file.filename or "").replace("\\", "/")).name.strip()
    if not name or len(name) > 250 or Path(name).suffix.lower() not in library.FORMATS:
        raise DomainError("unsupported", "请选择 PDF、DOCX、Markdown、TXT、PNG 或 JPEG 文件。", 415)
    content = file.file.read(library.UPLOAD_LIMIT + 1)
    if not content or len(content) > library.UPLOAD_LIMIT:
        raise DomainError("size", "文件须为 1 字节到 24 MiB。", 413)
    with connect() as db:
        return maintenance.ingest(db, name, content, document=document)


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
        queue(db, doc["latest"], "index", trigger="reindex")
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
            maintenance.trigger(db, "withdrawal", doc["active"])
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
    maintain: bool = False


@app.post("/api/ask")
def ask(form: Question):
    return answers.ask(
        form.question.strip(), form.conversation_id, form.deep, form.graph_paths, form.maintain
    )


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
