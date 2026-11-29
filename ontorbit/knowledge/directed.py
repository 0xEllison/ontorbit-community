"""Select a bounded PageIndex chapter, then open its original passages through the SDK."""

from ..errors import DomainError
from ..model_service import complete
from .library import read_sources, reader
from .search import SOURCE_SQL


def nodes(tree):
    for node in tree:
        yield node
        yield from nodes(node.get("nodes", []))


def read_chapters(db, settings, question, hits):
    preferred = list(dict.fromkeys(row["revision_id"] for row in hits))
    docs = db.execute(
        """SELECT d.active AS revision,r.filename FROM documents d JOIN revisions r ON r.id=d.active
                         WHERE NOT d.archived ORDER BY coalesce(array_position(%s::text[],d.active),100),r.created_at DESC
                         LIMIT 12""",
        (preferred,),
    ).fetchall()
    catalog, ranges = [], {}
    for doc in docs:
        rev = doc["revision"]
        tree = reader(rev).ranges
        if tree is None:
            raise DomainError("directory_missing", "当前版本的 PageIndex 目录不可读。", 503)
        for n, node in enumerate(nodes(tree)):
            if n >= 32:
                break
            key = "N" + str(len(ranges) + 1)
            ranges[key] = (rev, node["start_index"], node["end_index"])
            catalog.append(
                {
                    "key": key,
                    "file": doc["filename"],
                    "chapter": node["title"][:130],
                    "summary": node.get("summary", "")[:300],
                }
            )
    if not catalog:
        return []
    reply = complete(
        settings,
        '请从目录选择能回答问题的章节。返回 {"nodes":["N1"]} 格式的 JSON 对象。'
        '选一至三个确实相关的目录 key。没有相关章节时返回 {"nodes":[]}。',
        {"directory": catalog, "question": question},
        collection="nodes",
        stage="pageindex_read",
    )
    keys = reply.get("nodes")
    if not isinstance(keys, list) or any(not isinstance(k, str) or k not in ranges for k in keys):
        raise DomainError("directory_selection", "模型未给出有效的目录位置，请重新提问。", 502)
    selected = {}
    for key in dict.fromkeys(keys[:3]):
        rev, start, end = ranges[key]
        for row in db.execute(
            SOURCE_SQL
            + """ WHERE r.id=%s AND d.active=r.id AND NOT d.archived
                       AND p.page BETWEEN %s AND %s ORDER BY coalesce(array_position(%s::text[],p.id),1000),p.page LIMIT 8""",
            (rev, start, end, [row["id"] for row in hits]),
        ):
            row["channel"] = "PageIndex 目录"
            selected[row["id"]] = row
    return read_sources(list(selected.values()))
