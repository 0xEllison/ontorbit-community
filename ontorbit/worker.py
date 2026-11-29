import logging
import threading
from time import monotonic

from psycopg.types.json import Jsonb

from . import facts, graph, maintenance, model_service
from .db import connect, queue, workspace
from .errors import DomainError
from .knowledge import library, objects, search, vectors

log = logging.getLogger(__name__)


def index_revision(job):
    rev = job["revision_id"]
    with connect() as db:
        row = db.execute(
            """SELECT r.*,d.latest,d.archived FROM revisions r JOIN documents d ON d.id=r.document_id
                            WHERE r.id=%s""",
            (rev,),
        ).fetchone()
        settings = workspace(db)
        previous = db.execute(
            "SELECT page,sha256,label FROM passages WHERE revision_id=%s ORDER BY page", (rev,)
        ).fetchall()
    if row["archived"] or row["latest"] != rev:
        return "已跳过旧版本"

    def progress(stage, detail):
        with connect() as db:
            db.execute("UPDATE jobs SET detail=%s,updated_at=now() WHERE id=%s", (detail, job["id"]))
            db.execute(
                "UPDATE revisions SET processing=processing || %s WHERE id=%s",
                (Jsonb({"stage": stage}), rev),
            )

    progress("parse", "正在读取原件并解析正文")
    metrics = {}
    previous_run = row["processing"]
    directory_cfg = model_service.route(settings, "pageindex_index")
    directory_id = [directory_cfg["base_url"], directory_cfg["model"]]
    if row["index_key"] and previous_run.get("directory_route") is not None:
        with connect() as db:
            units = library.read_sources(
                db.execute(search.SOURCE_SQL + " WHERE r.id=%s ORDER BY p.page", (rev,)).fetchall()
            )
        index_key = row["index_key"]
        if previous_run["directory_route"] != directory_id:
            progress("pageindex", "正在更新目录模型描述，保留已引用的原文")
            index_key = library.refresh_directory(rev, index_key, row["filename"], settings)
        metrics = {k: previous_run[k] for k in ("ocr_pages", "directory_model") if k in previous_run}
    else:
        units, index_key = library.build_store(
            rev,
            row["filename"],
            objects.get(row["object_key"]),
            previous,
            row["created_at"],
            settings=settings,
            progress=progress,
            metrics=metrics,
        )
    if directory_cfg["model"]:
        metrics["directory_model"] = directory_cfg["model"]
    else:
        metrics.pop("directory_model", None)
    metrics.update(
        directory_route=directory_id,
        passages=len(units),
        vector_profile=vectors.profile(settings),
        vectors=0,
    )
    progress("lexical", "正在建立 OpenSearch 全文索引")
    search.ensure()
    search.index(row["document_id"], rev, row["filename"], units)
    if metrics["vector_profile"]:
        metrics["vectors"] = vectors.index(settings, rev, row["filename"], units, progress)
    metrics["stage"] = "indexed"
    with connect() as db:
        if workspace(db, lock=True) != settings:
            queue(db, rev, "index", trigger=job["trigger_kind"])
            return "设置已更新，已重新排队"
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
            maintenance.trigger(db, "withdrawal", doc["active"])
        db.execute(
            "UPDATE revisions SET index_key=%s,processing=%s WHERE id=%s", (index_key, Jsonb(metrics), rev)
        )
        db.execute("UPDATE documents SET active=%s,name=%s WHERE id=%s", (rev, row["filename"], doc["id"]))
        maintenance.trigger(
            db, job["trigger_kind"] or ("reversion" if row["number"] > 1 else "upload"), rev
        )
    return (
        f"已索引 {len(units)} 处原文，{metrics['vectors']} 个向量，OCR {metrics.get('ocr_pages', 0)} 页/图"
    )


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
                    with connect() as db:
                        maintenance.scheduled(db)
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
