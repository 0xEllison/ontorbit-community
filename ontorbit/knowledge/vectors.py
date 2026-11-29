"""Versioned OpenSearch vector indexes with exact passage and offset provenance."""

import json
import math

import httpx

from ..contracts.common import fingerprint
from ..errors import DomainError
from ..model_service import api_key, route

PREFIX = "ontorbit-community-vectors-"
BATCH = 8


def profile(settings):
    cfg = route(settings, "embedding")
    if not cfg["model"]:
        return ""
    return (
        PREFIX
        + fingerprint([cfg["base_url"], cfg["model"], cfg.get("dimensions"), "passage-windows-v2"])[:32]
    )


def encode(settings, texts, kind="document"):
    cfg = route(settings, "embedding")
    if not cfg["model"]:
        raise DomainError("embedding_missing", "请在设置中配置嵌入模型。", 409)
    body = {"model": cfg["model"], "input": texts, "encoding_format": "float"}
    if cfg["model"].lower().split("/")[-1].startswith(("text-embedding-v4", "qwen3-embedding")):
        body["text_type"] = kind
    if cfg.get("dimensions"):
        body["dimensions"] = cfg["dimensions"]
    key = api_key(cfg)
    try:
        with httpx.Client(timeout=httpx.Timeout(100, connect=8), trust_env=False) as client:
            res = client.post(
                cfg["base_url"] + "/embeddings",
                json=body,
                headers={"Authorization": "Bearer " + key} if key else {},
            )
            res.raise_for_status()
            rows = sorted(res.json()["data"], key=lambda item: item["index"])
            if [r["index"] for r in rows] != list(range(len(texts))):
                raise ValueError
            values = [r["embedding"] for r in rows]
            dim = cfg.get("dimensions") or len(values[0])
            if not 0 < dim <= 16000 or any(
                not isinstance(v, list)
                or len(v) != dim
                or not all(type(n) in (float, int) and math.isfinite(n) for n in v)
                or not any(v)
                for v in values
            ):
                raise ValueError
            return values
    except httpx.HTTPStatusError as exc:
        raise DomainError(
            "embedding_http", f"嵌入接口返回 HTTP {exc.response.status_code}，请检查模型、批量和维数。", 502
        ) from None
    except httpx.RequestError:
        raise DomainError("embedding_offline", "无法连接嵌入服务，请检查接口和网络。", 502) from None
    except (ValueError, TypeError, IndexError, KeyError):
        raise DomainError("embedding_invalid", "嵌入服务返回的向量数、维数或数值无效。", 502) from None


def chunks(filename, rows):
    for row in rows:
        prefix = " › ".join(filter(None, (filename, row["section"])))
        text = row["body"]
        for start in range(0, len(text), 1100):
            end = min(start + 1250, len(text))
            yield {
                "key": f"{row['id']}.{start}",
                "unit_id": row["id"],
                "sha256": row["sha256"],
                "start": start,
                "end": end,
                "input": prefix + "\n" + text[start:end],
            }
            if end == len(text):
                break


def index(settings, revision, filename, rows, progress):
    from itertools import islice

    from .search import request

    name = profile(settings)
    exists = request("HEAD", "", index_name=name, expected=(200, 404)).status_code == 200
    pieces = iter(chunks(filename, rows))
    count = 0
    while batch := list(islice(pieces, BATCH)):
        found = set()
        if exists:
            result = request(
                "POST",
                "/_mget",
                index_name=name,
                json={"ids": [r["key"] for r in batch]},
                params={"_source_includes": "sha256"},
            ).json()
            found = {(doc["_id"], doc["_source"]["sha256"]) for doc in result["docs"] if doc.get("found")}
        missing = [c for c in batch if (c["key"], c["sha256"]) not in found]
        if missing:
            values = encode(settings, [r["input"] for r in missing])
            if not exists:
                mapping = {
                    "vector": {
                        "type": "knn_vector",
                        "dimension": len(values[0]),
                        "method": {"name": "hnsw", "space_type": "cosinesimil", "engine": "lucene"},
                    },
                    **{k: {"type": "keyword"} for k in ("unit_id", "version_id", "sha256")},
                    "start": {"type": "integer"},
                    "end": {"type": "integer"},
                }
                request(
                    "PUT",
                    "",
                    index_name=name,
                    json={
                        "settings": {"index.knn": True, "number_of_shards": 1, "number_of_replicas": 0},
                        "mappings": {"properties": mapping},
                    },
                )
                exists = True
            lines = []
            for c, vector in zip(missing, values, strict=True):
                lines.append({"index": {"_id": c["key"]}})
                lines.append(
                    {k: c[k] for k in ("unit_id", "sha256", "start", "end")}
                    | {"vector": vector, "version_id": revision}
                )
            data = "".join(json.dumps(line) + "\n" for line in lines)
            res = request(
                "POST",
                "/_bulk",
                index_name=name,
                headers={"Content-Type": "application/x-ndjson"},
                content=data,
            ).json()
            if res["errors"]:
                raise DomainError(
                    "vector_index_failed", "OpenSearch 未能写入全部向量，可从已写入的分块继续重试。", 503
                )
        count += len(batch)
        progress("embedding", f"已向量化 {count} 个分块")
    if count:
        request("POST", "/_refresh", index_name=name)
    return count


def nearest(settings, query, revisions):
    from .search import request

    if not revisions:
        return []
    vector = encode(settings, [query], "query")[0]
    response = request(
        "POST",
        "/_search",
        index_name=profile(settings),
        json={
            "size": 24,
            "_source": ["unit_id", "sha256", "start", "end"],
            "query": {
                "knn": {
                    "vector": {"vector": vector, "k": 24, "filter": {"terms": {"version_id": revisions}}}
                }
            },
        },
    )
    return [h["_source"] for h in response.json()["hits"]["hits"]]


def rerank(settings, query, rows):
    cfg = route(settings, "rerank")
    if not cfg["model"] or not rows:
        return rows
    base = cfg["base_url"].rstrip("/")
    url = base if base.endswith(("/rerank", "/reranks")) else base + "/rerank"
    key = api_key(cfg)
    try:
        with httpx.Client(timeout=httpx.Timeout(60, connect=8), trust_env=False) as client:
            res = client.post(
                url,
                headers={"Authorization": "Bearer " + key} if key else {},
                json={
                    "model": cfg["model"],
                    "query": query,
                    "top_n": len(rows),
                    "documents": [
                        " › ".join([r["filename"], r["section"] or r["label"], r["excerpt"][:1400]])
                        for r in rows
                    ],
                },
            )
            res.raise_for_status()
            data = res.json()
            result = data["results"] if isinstance(data, dict) else data
            scored = [(item["index"], item.get("relevance_score", item.get("score"))) for item in result]
            if (
                {i for i, _ in scored} != set(range(len(rows)))
                or len(scored) != len(rows)
                or any(
                    type(i) is not int or type(score) not in (float, int) or not math.isfinite(score)
                    for i, score in scored
                )
            ):
                raise ValueError
        ordered = []
        for i, _ in sorted(scored, key=lambda item: item[1], reverse=True):
            row = rows[i]
            row["channel"] += "、模型重排"
            ordered.append(row)
        return ordered
    except (httpx.HTTPError, TypeError, KeyError, ValueError, IndexError):
        # Original fusion order still consists of verified sources. Surface the unavailable stage.
        for row in rows:
            row["channel"] += "（重排服务不可用）"
        return rows
