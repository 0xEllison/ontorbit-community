import re

from psycopg.types.json import Jsonb

from . import graph
from .db import connect, uid, workspace
from .errors import DomainError
from .facts import display, FACT_SQL
from .knowledge.search import find, source
from .knowledge.directed import read_chapters
from .model_service import complete


def fact_citations(db, facts, by_unit):
    items = []
    for i, fact in enumerate(facts, 1):
        row = by_unit.get(fact["unit_id"]) or source(db, fact["unit_id"])
        if fact["quote"] not in row["body"]:
            raise DomainError("fact_source_changed", "事实引用与原文不符。", 503)
        items.append(
            dict(
                key=f"F{i}",
                kind="fact",
                unit_id=row["id"],
                fact_id=fact["id"],
                revision_id=row["revision_id"],
                filename=row["filename"],
                number=row["number"],
                label=row["label"],
                quote=fact["quote"],
                subject=fact["subject"],
                field_name=fact["field_name"],
                record=f"{fact['subject']} · {fact['field_name']} = {fact['value']}",
            )
        )
    return items


def evidence(db, query, recall, settings, deep):
    sources = find(db, recall)[:8]
    facts = graph.confirmed(query, sources)
    if settings["model"] and (deep or not (sources or facts)):
        directed = read_chapters(db, settings, recall, sources)
        by_id = {row["id"]: row for row in sources}
        for row in directed:
            if row["id"] in by_id:
                by_id[row["id"]]["channel"] = "OpenSearch 全文、PageIndex 目录"
            else:
                sources.append(row)
    items = fact_citations(db, facts, {row["id"]: row for row in sources})
    for i, row in enumerate(sources, 1):
        items.append(
            dict(
                key=f"S{i}",
                kind="source",
                unit_id=row["id"],
                revision_id=row["revision_id"],
                filename=row["filename"],
                number=row["number"],
                label=row["label"],
                channel=row["channel"],
                quote=(row.get("excerpt") or row["body"])[:4000],
            )
        )
    return items


ANSWER = """根据给定证据回答最后的问题。标为已采用事实的行是用户核对过的当前值，其余行是资料原文。
返回 JSON 对象。answer 字段写问题的实际答复，写清所问的名称、日期或数量。
citations 字段为整数数组，填写支持答复的行首序号。证据不足时将 insufficient 设为 true。"""


def compose(settings, question, history, items):
    empty = {
        "text": "当前知识库中没有足够的原文或已采用事实来回答这个问题。",
        "mode": "insufficient",
        "citations": [],
    }
    if not items:
        return empty
    wants_current = any(s in question for s in ("当前", "现在", "已采用", "目前"))
    compares = any(
        s in question
        for s in (
            "历史",
            "变化",
            "原来",
            "之前",
            "对比",
            "分别",
            "变更",
            "为什么",
            "原因",
            "如果",
            "是否",
            "多久",
            "多少天",
            "计算",
            "早于",
            "晚于",
            "冲突",
        )
    )
    direct = [
        c for c in items if c["kind"] == "fact" and c["subject"] in question and c["field_name"] in question
    ]
    if direct and wants_current and not compares:
        return {
            "text": "\n".join(f"{c['record']} [{c['key']}]" for c in direct),
            "mode": "ledger",
            "citations": direct,
        }
    if not settings["model"]:
        selected = items[:5]
        lines = [f"[{c['key']}] {c.get('record') or c['quote'][:360]}" for c in selected]
        return {"text": "\n\n".join(lines), "mode": "evidence", "citations": selected}
    numbered = {str(n): c for n, c in enumerate(items, 1)}
    material = "\n".join(
        f"[{n}] {'已采用事实 ' + c['record'] if c['kind'] == 'fact' else '原文'}"
        f" 《{c['filename']}》{c['label']}：{c['quote']}"
        for n, c in numbered.items()
    )
    result = complete(
        settings, ANSWER, "历史问题：" + " / ".join(history) + "\n\n" + material + "\n\n问题：" + question
    )
    if result.get("insufficient") is True:
        return empty
    answer, refs = result.get("answer"), result.get("citations")
    if (
        not isinstance(answer, str)
        or not answer.strip()
        or not isinstance(refs, list)
        or not refs
        or not all(type(n) in (str, int) and str(n) in numbered for n in refs)
    ):
        raise DomainError("answer_citation", "模型回复缺少有效的原文引用，请重试。", 502)
    selected = dict.fromkeys(str(n) for n in refs)
    if set(re.findall(r"\[(\d+)\]", answer)) - selected.keys() or re.search(r"\[[FS]\d+\]", answer):
        raise DomainError("answer_citation", "答复中的引用与所列证据不一致。", 502)
    answer = re.sub(r"\[(\d+)\]", lambda match: "[" + numbered[match[1]]["key"] + "]", answer)
    return {"text": answer, "mode": "model", "citations": [numbered[n] for n in selected]}


def path_answer(db, question, explicit):
    paths = graph.paths_for_question(question, explicit)
    if paths is None:
        return None
    if not paths:
        return {"mode": "graph", "text": "在已采用事实中没有找到匹配的四跳以内关系路径。", "citations": []}
    ids = list(dict.fromkeys(e["id"] for path in paths for e in path["edges"]))
    ids = list(dict.fromkeys([*ids, *(path["property_id"] for path in paths if path.get("property_id"))]))
    rows = {
        r["id"]: display(r)
        for r in db.execute(
            FACT_SQL + " WHERE f.status='accepted' AND NOT d.archived AND d.active=r.id AND f.id=ANY(%s)",
            (ids,),
        )
    }
    if len(rows) != len(ids):
        raise DomainError("graph_changed", "路径上的事实已更新，请重新提问。")
    cites = fact_citations(db, [rows[i] for i in ids], {})
    keys = {c["fact_id"]: c["key"] for c in cites}
    lines = []
    for path in paths:
        ns = path["nodes"]
        line = ns[0]["name"]
        for index, edge in enumerate(path["edges"]):
            label = edge["name"] + " [" + keys[edge["id"]] + "]"
            arrow = " ─" + label + "→ " if edge["source_id"] == ns[index]["id"] else " ←" + label + "─ "
            line += arrow + ns[index + 1]["name"]
        if path.get("property_id"):
            fact = rows[path["property_id"]]
            line += f" · {path['property_name']} = {fact['value']} [{keys[fact['id']]}]"
        lines.append(line)
    return {"mode": "graph", "text": "\n\n".join(lines), "citations": cites}


def ask(question, conversation, deep=False, graph_paths=False):
    with connect() as db:
        history = []
        if conversation:
            if not db.execute("SELECT 1 FROM conversations WHERE id=%s", (conversation,)).fetchone():
                raise DomainError("missing_chat", "会话不存在。", 404)
            history = [
                r["question"]
                for r in db.execute(
                    "SELECT question FROM turns WHERE conversation_id=%s ORDER BY id DESC LIMIT 3",
                    (conversation,),
                )
            ][::-1]
        settings = workspace(db)
        recall = question
        if history and (
            len(question) < 12 or any(word in question for word in ("它", "之前", "这份", "那份", "依据呢"))
        ):
            recall = history[-1] + " " + question
        answer = path_answer(db, recall, graph_paths)
        if answer is None:
            items = evidence(db, recall, recall, settings, deep)
    if answer is None:
        answer = compose(settings, question, history, items)
    with connect() as db:
        workspace(db, lock=True)
        revs = {c["revision_id"] for c in answer["citations"]}
        active = {
            r["active"]
            for r in db.execute(
                "SELECT active FROM documents WHERE NOT archived AND active=ANY(%s)", (list(revs),)
            )
        }
        ids = [c["fact_id"] for c in answer["citations"] if c["kind"] == "fact"]
        count = db.execute(
            "SELECT count(*) AS n FROM facts WHERE id=ANY(%s) AND status='accepted'", (ids,)
        ).fetchone()["n"]
        if revs != active or count != len(ids):
            raise DomainError("evidence_changed", "回答期间资料或事实已更新，请重新提问。")
        if not conversation:
            conversation = uid()
            db.execute("INSERT INTO conversations(id,title) VALUES (%s,%s)", (conversation, question[:80]))
        db.execute(
            "INSERT INTO turns(conversation_id,question,answer) VALUES (%s,%s,%s)",
            (conversation, question, Jsonb(answer)),
        )
    return {"conversation_id": conversation, **answer}
