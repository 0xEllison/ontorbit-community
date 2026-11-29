"""OpenSearch discovery. Only current, hash-verified PageIndex passages become evidence."""

import json
import os

import httpx

from ..db import workspace
from ..errors import DomainError
from . import vectors
from .library import read_sources

INDEX = "ontorbit-community-passages-v1"


def request(method, route, *, expected=(200,), index_name=INDEX, **kwargs):
    base = os.environ["OPENSEARCH_URL"].rstrip("/")
    try:
        with httpx.Client(timeout=30, trust_env=False) as client:
            res = client.request(method, base + "/" + index_name + route, **kwargs)
    except httpx.RequestError:
        raise DomainError("search_offline", "暂时无法连接 OpenSearch。", 503) from None
    if res.status_code not in expected:
        raise DomainError("search_error", f"OpenSearch 返回 HTTP {res.status_code}。", 503)
    return res


def ensure():
    if request("HEAD", "", expected=(200, 404)).status_code == 200:
        return
    mapping = {key: {"type": "keyword"} for key in ("unit_id", "version_id", "file_id", "sha256")}
    mapping.update({key: {"type": "text", "analyzer": "cjk"} for key in ("text", "title", "section")})
    request(
        "PUT",
        "",
        json={
            "settings": {"number_of_shards": 1, "number_of_replicas": 0},
            "mappings": {"properties": mapping},
        },
    )


def index(document, revision, filename, rows):
    for i in range(0, len(rows), 100):
        lines = []
        for row in rows[i : i + 100]:
            lines.extend(
                (
                    {"index": {"_id": row["id"]}},
                    {
                        "unit_id": row["id"],
                        "version_id": revision,
                        "file_id": document,
                        "sha256": row["sha256"],
                        "title": filename,
                        "section": row["section"],
                        "text": row["body"],
                    },
                )
            )
        payload = "".join(json.dumps(line, ensure_ascii=False) + "\n" for line in lines)
        result = request(
            "POST", "/_bulk", headers={"Content-Type": "application/x-ndjson"}, content=payload.encode()
        ).json()
        if result["errors"]:
            raise DomainError("index_failed", "OpenSearch 未能写入全部段落，可以重试。", 503)
    request("POST", "/_refresh")


def remove(revision):
    result = request(
        "POST",
        "/_delete_by_query",
        params={"refresh": "true", "conflicts": "proceed"},
        json={"query": {"term": {"version_id": revision}}},
    ).json()
    if result.get("failures") or result.get("timed_out") or result.get("version_conflicts"):
        raise DomainError("cleanup_failed", "旧版索引清理未完成，可以重试。", 503)

    # The vector model can change between ingest and withdrawal.
    request(
        "POST",
        "/_delete_by_query",
        index_name=vectors.PREFIX + "*",
        params={
            "refresh": "true",
            "conflicts": "proceed",
            "allow_no_indices": "true",
            "ignore_unavailable": "true",
        },
        json={"query": {"term": {"version_id": revision}}},
        expected=(200, 404),
    )


SOURCE_SQL = """SELECT p.id, p.revision_id, p.page, p.section, p.label, p.sha256, p.body,
                       r.filename, r.number, d.id AS document_id, (d.active=r.id AND NOT d.archived) AS current
                FROM passages p JOIN revisions r ON p.revision_id=r.id JOIN documents d ON d.id=r.document_id"""


def find(db, query, document=None):
    settings = workspace(db)
    revisions = [
        r["active"]
        for r in db.execute(
            "SELECT active FROM documents WHERE NOT archived AND active IS NOT NULL"
            + (" AND id=%s" if document else ""),
            (document,) if document else (),
        )
    ]
    if not revisions:
        return []
    result = request(
        "POST",
        "/_search",
        json={
            "size": 20,
            "_source": ["unit_id", "sha256"],
            "highlight": {
                "pre_tags": [""],
                "post_tags": [""],
                "fields": {"text": {"number_of_fragments": 1, "fragment_size": 480}},
            },
            "query": {
                "bool": {
                    "filter": [{"terms": {"version_id": revisions}}],
                    "must": [{"multi_match": {"query": query, "fields": ["text^3", "section", "title"]}}],
                }
            },
        },
    ).json()
    hits = [
        {**h["_source"], "match": next(iter(h.get("highlight", {}).get("text", [])), "")}
        for h in result["hits"]["hits"]
    ]
    name = vectors.profile(settings)
    semantic = []
    lexical_label = "OpenSearch 全文"
    if name:
        ready = [
            r["id"]
            for r in db.execute(
                "SELECT id FROM revisions WHERE id=ANY(%s) AND processing->>'vector_profile'=%s",
                (revisions, name),
            )
        ]
        try:
            semantic = vectors.nearest(settings, query, ready)
        except DomainError:
            if not hits:
                raise
            lexical_label += "（向量检索暂不可用）"
    ranked, scores = {}, {}
    for channel, group in ((lexical_label, hits), ("OpenSearch 向量", semantic)):
        seen = set()
        for rank, item in enumerate(group, 1):
            key = item["unit_id"]
            if key in seen:
                continue
            seen.add(key)
            hit = ranked.setdefault(key, {**item, "channels": []})
            hit["channels"].append(channel)
            if "start" in item:
                hit.update(start=item["start"], end=item["end"])
            scores[key] = scores.get(key, 0) + 1 / (60 + rank)
    hits = [ranked[k] for k in sorted(ranked, key=scores.get, reverse=True)[:20]]
    if not hits:
        return []
    rows = db.execute(
        SOURCE_SQL + " WHERE p.id=ANY(%s) AND d.active=r.id AND NOT d.archived",
        ([h["unit_id"] for h in hits],),
    ).fetchall()
    by_id = {row["id"]: row for row in rows}
    selected = []
    for hit in hits:
        row = by_id.get(hit["unit_id"])
        if row and row["sha256"] == hit["sha256"]:
            row["excerpt"] = hit.get("match", "")
            row["channel"] = "、".join(hit["channels"])
            selected.append(row)
    for row in read_sources(selected):
        if not row["excerpt"] or row["excerpt"] not in row["body"]:
            hit = ranked[row["id"]]
            row["excerpt"] = row["body"][hit.get("start", 0) : hit.get("end", 1500)]
    return vectors.rerank(settings, query, selected)


def source(db, unit_id):
    row = db.execute(SOURCE_SQL + " WHERE p.id=%s", (unit_id,)).fetchone()
    if not row:
        raise DomainError("source_missing", "找不到该版本的原文。", 404)
    return read_sources([row])[0]
