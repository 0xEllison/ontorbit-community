import logging
import threading
from time import monotonic

from . import facts, graph
from .db import connect, current_model, queue, workspace
from .errors import DomainError
from .knowledge import library, objects, search

log = logging.getLogger(__name__)


def retire_evidence(db, rev):
    retired = db.execute(
        """UPDATE facts SET status='withdrawn' WHERE status IN ('accepted','candidate')
                  AND unit_id IN (SELECT id FROM passages WHERE revision_id=%s) RETURNING id""",
        (rev,),
    ).fetchall()
    graph.changed(db, [row["id"] for row in retired])
    queue(db, rev, "cleanup")


def index_revision(job):
    rev = job["revision_id"]
    with connect() as db:
        row = db.execute(
            """SELECT r.*,d.latest,d.archived FROM revisions r JOIN documents d ON d.id=r.document_id
                            WHERE r.id=%s""",
            (rev,),
        ).fetchone()
        previous = db.execute(
            "SELECT page,sha256,label FROM passages WHERE revision_id=%s ORDER BY page", (rev,)
        ).fetchall()
    if row["archived"] or row["latest"] != rev:
        return "已跳过旧版本"
    units, index_key = library.build_store(
        rev, row["filename"], objects.get(row["object_key"]), previous, row["created_at"]
    )
    search.ensure()
    search.index(row["document_id"], rev, row["filename"], units)
    with connect() as db:
        settings = workspace(db, lock=True)
        doc = db.execute("SELECT * FROM documents WHERE id=%s FOR UPDATE", (row["document_id"],)).fetchone()
        if doc["latest"] != rev or doc["archived"]:
            queue(db, rev, "cleanup")
            return "资料已换版或归档"
        with db.cursor() as cur:
            cur.executemany(
                """INSERT INTO passages(id,revision_id,page,section,label,body,sha256)
                               VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(id) DO NOTHING""",
                [
                    (u["id"], rev, u["page"], u["section"], u["label"], u["body"], u["sha256"])
                    for u in units
                ],
            )
        if doc["active"] and doc["active"] != rev:
            retire_evidence(db, doc["active"])
        db.execute("UPDATE revisions SET index_key=%s WHERE id=%s", (index_key, rev))
        db.execute("UPDATE documents SET active=%s,name=%s WHERE id=%s", (rev, row["filename"], doc["id"]))
        if settings["auto_extract"] and doc["active"] != rev:
            queue(db, rev, "facts", current_model(db)["version"])
    return f"已索引 {len(units)} 处原文"


def run(job):
    if job["kind"] == "index":
        return index_revision(job)
    if job["kind"] == "facts":
        return facts.generate(job)
    search.remove(job["revision_id"])
    return "旧版索引已清理"


def _loop(stop):
    # A session lock gives one local worker ownership. It is released by PostgreSQL on disconnect.
    with connect(autocommit=True) as owner:
        if not owner.execute("SELECT pg_try_advisory_lock(83147021) AS ok").fetchone()["ok"]:
            stop.wait(2)
            return
        owner.execute("UPDATE jobs SET status='queued', rerun=false WHERE status='running'")
        next_sync = 0
        while not stop.is_set():
            if monotonic() >= next_sync:
                next_sync = monotonic() + 3
                try:
                    graph.sync_pending(owner)
                except DomainError:
                    log.warning("图谱更新待重试")
            job = owner.execute("""UPDATE jobs SET status='running', updated_at=now() WHERE id=(
                SELECT id FROM jobs WHERE status='queued' ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED) RETURNING *""").fetchone()
            if not job:
                stop.wait(0.6)
                continue
            try:
                detail, status = run(job), "done"
            except Exception as exc:
                if isinstance(exc, DomainError):
                    detail = exc.detail
                else:
                    log.exception("Job %s failed", job["id"])
                    detail = f"处理失败（{type(exc).__name__}），请检查文件或服务后重试。"
                status = "failed"
            owner.execute(
                """UPDATE jobs SET status=CASE WHEN rerun THEN 'queued' ELSE %s END,
                             detail=%s,rerun=false,updated_at=now() WHERE id=%s""",
                (status, detail, job["id"]),
            )


def worker(stop: threading.Event):
    while not stop.is_set():
        try:
            _loop(stop)
        except Exception:
            log.exception("Worker connection interrupted")
            stop.wait(2)
