"""Exercise the real HTTP workbench with deployed model, embedding, OCR, S3, search and graph services."""

import argparse
import time
from pathlib import Path

import httpx


class Workbench:
    def __init__(self, url):
        self.http = httpx.Client(base_url=url.rstrip("/") + "/api", timeout=240, trust_env=False)

    def call(self, method, path, **kwargs):
        reply = self.http.request(method, path, **kwargs)
        if not reply.is_success:
            raise RuntimeError(f"{method} {path}: {reply.status_code} {reply.text[:400]}")
        return reply.json()

    def upload(self, filename, content, document=None):
        path = f"/documents/{document}/versions" if document else "/documents"
        return self.call("POST", path, files={"file": (filename, content)})

    def ready(self, document):
        deadline = time.monotonic() + 600
        while time.monotonic() < deadline:
            doc = next(d for d in self.call("GET", "/documents") if d["id"] == document)
            if doc["status"] in {"done", "needs_ontology"}:
                return doc
            if doc["status"] in {"failed", "partial"}:
                raise RuntimeError(f"Document {doc['status']}: {doc['detail']}")
            time.sleep(1)
        raise TimeoutError("Document processing did not finish")

    def facts(self, revision):
        return [
            r
            for r in self.call("GET", "/facts")
            if r["revision_id"] == revision and r["status"] == "candidate"
        ]

    def accept(self, row):
        path = "/facts/" + row["id"]
        view = self.call("GET", path + "/preview")
        return self.call(
            "POST",
            path + "/decision",
            json={"action": "accept", "expected_current_ids": [r["id"] for r in view["replaces"]]},
        )

    def validate_citation(self, citation):
        unit = self.call("GET", "/sources/" + citation["unit_id"])
        assert unit["revision_id"] == citation["revision_id"] and citation["quote"] in unit["body"]
        return unit


def verify(app):
    get = lambda path: app.call("GET", path)
    post = lambda path, payload: app.call("POST", path, json=payload)
    if get("/documents") or get("/ontology")["version"] != 1:
        raise RuntimeError(
            "Use an empty test workspace. This check publishes a test ontology and reviews test facts."
        )
    cfg = get("/settings")
    assert cfg["auto_extract"] and cfg["model"] and cfg["embedding"]["model"]
    for stage in ("chat", "embedding", "ocr"):
        print(stage, post("/settings/test/" + stage, {})["detail"], flush=True)
    source = (Path(__file__).resolve().parents[1] / "tests/fixtures/asset-handover-scan.pdf").read_bytes()
    sample = app.upload("交接扫描件.pdf", source)
    rev = sample["revision_id"]
    doc = app.ready(sample["id"])
    metrics = doc["processing"]
    assert metrics["ocr_pages"] == 2 and metrics["vectors"] >= 2 and metrics["directory_model"]
    assert app.http.get(f"/revisions/{rev}/original").content == source
    reading = get("/revisions/" + rev)
    assert len(reading["units"]) == 2 and reading["tree"]
    second = get("/sources/" + reading["units"][1]["id"])
    assert second["label"] == "第 2 页" and "HF-4827" in second["body"] and "松林仓库" in second["body"]
    hits = app.call("GET", "/search", params={"q": "移交前检查什么标记"})
    assert any(hit["id"] == second["id"] and "向量" in hit["channel"] for hit in hits)
    if cfg["routes"].get("rerank"):
        assert any("模型重排" in hit["channel"] for hit in hits)
    print("Scanned pages, original, semantic retrieval and directory verified.", flush=True)

    model = get("/ontology")
    draft = post(
        "/ontology/assist",
        {
            "document_id": sample["id"],
            "ground_in_document": True,
            "base_version": model["version"],
            "definition": model["definition"],
            "instruction": "请从参考资料建立试验箱对象 TestBox 及文本属性 storage_site（保管地点）。定义待交接、已交接两个状态和完成交接转换，"
            "转换要求前置规则保管地点已登记（storage_site 有值）及必需业务事件交接确认。保留已有定义。",
        },
    )
    saved = post(
        "/ontology/suggestions/lookup",
        {"document_id": sample["id"], "base_version": model["version"], "definition": model["definition"]},
    )
    assert saved["definition"] == draft["definition"] and saved["groundings"]
    obj = next(o for o in draft["definition"]["objects"] if o["id"] == "TestBox")
    transition = obj["lifecycle"]["transitions"][0]
    assert any(p["id"] == "storage_site" for p in obj["properties"])
    assert transition["rule_ids"] and transition["required_event_type_ids"]
    updated = app.call(
        "PUT", "/ontology", json={"base_version": model["version"], "definition": draft["definition"]}
    )
    app.ready(sample["id"])
    candidates = app.facts(rev)
    for field, expected in [
        ("storage_site", "松林仓库"),
        ("delivery_date", "2027-04-16"),
        ("leads", "青岚计划"),
    ]:
        item = next(
            i for i in candidates if i["field"] == field and i["value"] == expected and i["origin"] == "ai"
        )
        assert item["version"] == updated["version"]
        app.validate_citation(item)
        assert app.accept(item)["status"] == "accepted"
    assert any(
        j["kind"] == "facts"
        and j["trigger_kind"] == "ontology_published"
        and j["version"] == updated["version"]
        for j in get("/jobs")
    )
    print(
        "Document-based ontology, lifecycle rule and event, automatic extraction and review verified.",
        flush=True,
    )

    answer = post("/ask", {"question": "移交设备前需要核对哪个标识？给出编号。", "deep": True})
    assert answer["mode"] == "model" and "HF-4827" in answer["text"]
    assert {"query_planner", "read_chapters", "answer"} <= {s["tool"] for s in answer["steps"]}
    assert any(
        app.validate_citation(c)["label"] == "第 2 页" and "HF-4827" in c["quote"]
        for c in answer["citations"]
    )
    follow = post(
        "/ask", {"question": "那台试验箱保存在哪里？", "conversation_id": answer["conversation_id"]}
    )
    assert "松林仓库" in follow["text"] and follow["citations"]
    print("Agent planning, deep reading, answer citations and follow-up verified.", flush=True)

    dialogue = post("/ask", {"question": "银杉研究院负责青岚计划。请从此陈述维护事实。", "maintain": True})
    d = app.ready(dialogue["document_id"])
    rel = next(
        i for i in app.facts(d["active"]) if i["kind"] == "relation" and i["subject"] == "银杉研究院"
    )
    app.accept(rel)
    path = post("/ask", {"question": "银杉研究院与白松实验室有什么关系？", "graph_paths": True})
    assert (
        path["mode"] == "graph"
        and len({c["fact_id"] for c in path["citations"]}) >= 2
        and "青岚计划" in path["text"]
    )
    for c in path["citations"]:
        app.validate_citation(c)
    inspection = post("/maintenance/triggers", {"kind": "inspection"})
    assert any(r["outcome"] == "passed" and r["subject"] == "青岚试验箱" for r in inspection["rules"])
    print("Dialogue trigger, rule inspection and two-hop Neo4j evidence verified.", flush=True)

    envelope = {
        "kind": "webhook",
        "text": "秋枫试验箱的保管地点为东仓库。",
        "delivery_key": "sample-delivery-1",
    }
    delivered = post("/maintenance/triggers", envelope)
    assert post("/maintenance/triggers", envelope)["revision_id"] == delivered["revision_id"]
    assert (
        app.http.post("/maintenance/triggers", json={**envelope, "text": "改为西仓库。"}).status_code == 409
    )
    app.ready(delivered["id"])
    assert any(i["value"] == "东仓库" for i in app.facts(delivered["revision_id"]))
    event_type = next(
        o for o in draft["definition"]["objects"] if o["id"] in transition["required_event_type_ids"]
    )
    spec = event_type["event_spec"]
    labels = {p["id"]: p["name"] for p in event_type["properties"]}
    narrative = (
        event_type["name"]
        + "。"
        + labels[spec["event_key_field"]]
        + " EVT-713，"
        + labels[spec["subject_key_field"]]
        + "为青岚试验箱，"
        + labels[spec["occurred_at_field"]]
        + "为2027-04-16T09:00:00+08:00。"
        + "冬青试验箱的保管地点为南仓库。"
    )
    event = post("/maintenance/triggers", {"kind": "business_event", "text": narrative})
    app.ready(event["id"])
    event_facts = app.facts(event["revision_id"])
    assert any(i["value"] == "南仓库" for i in event_facts)
    for field in ("event_key_field", "subject_key_field", "occurred_at_field"):
        item = next(
            i
            for i in event_facts
            if i["object_type"] == event_type["id"]
            and i["subject"] == "EVT-713"
            and i["field"] == spec[field]
        )
        app.accept(item)
    # Completing the event's reviewed key, subject and time also schedules the subject's own source.
    assert any(j["revision_id"] == rev and j["trigger_kind"] == "business_event" for j in get("/jobs"))
    fill = post("/maintenance/triggers", {"kind": "gap_fill"})
    assert isinstance(fill["gaps"], list)
    assert fill["queued"] > 0 and any(x["field"] == "所在地" for x in fill["gaps"])
    # Enable the actual scheduler in this disposable workspace. Updating settings alone is not inspection.
    post_form = {"base_url": cfg["base_url"], "model": cfg["model"], "auto_extract": True}
    app.call(
        "PUT",
        "/settings",
        json={
            **post_form,
            "maintenance": {
                **cfg["maintenance"],
                "schedule_enabled": True,
                "schedule_interval_seconds": 30,
            },
        },
    )
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        clock = get("/maintenance")
        if clock.get("checked_at") and clock["last_check"].get("rules"):
            break
        time.sleep(1)
    else:
        raise AssertionError("The background scheduler did not inspect the published rules")
    app.call("PUT", "/settings", json={**post_form, "maintenance": cfg["maintenance"]})
    print(
        "Business event, idempotent delivery, gap inspection and scheduled rule checks verified.",
        flush=True,
    )

    replacement = app.upload(
        "新版交接摘要.txt", "青岚计划的交付日期为2027年5月19日。".encode(), sample["id"]
    )
    latest = app.ready(sample["id"])
    assert latest["active"] == replacement["revision_id"]
    changed = next(i for i in app.facts(latest["active"]) if i["value"] == "2027-05-19")
    app.accept(changed)
    assert all(
        i["status"] not in {"accepted", "candidate"} for i in get("/facts") if i["revision_id"] == rev
    )
    assert not any(h["revision_id"] == rev for h in app.call("GET", "/search", params={"q": "HF-4827"}))
    assert get("/sources/" + second["id"])["current"] is False
    assert not any(
        n["name"] == "白松实验室" for n in app.call("GET", "/graph/entities", params={"q": "白松实验室"})
    )
    app.call("DELETE", "/documents/" + sample["id"])
    assert not any(
        i["status"] == "accepted" and i["revision_id"] == latest["active"] for i in get("/facts")
    )
    print(
        "Revision replacement, retired graph evidence, archive and historical citation verified.",
        flush=True,
    )

    for document in (dialogue["document_id"], delivered["id"], event["id"]):
        app.call("DELETE", "/documents/" + document)
    emb = {k: cfg["embedding"][k] for k in ("base_url", "model", "dimensions")}
    try:
        app.call(
            "PUT",
            "/settings",
            json={**post_form, "embedding": {**emb, "model": "ontorbit-nonexistent-test-model"}},
        )
        failing = app.upload("索引失败重试.txt", "青岚计划的交付日期为2027年5月19日。".encode())
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            pending = next(d for d in get("/documents") if d["id"] == failing["id"])
            if pending["status"] == "failed":
                assert not pending["active"] and "嵌入" in pending["detail"]
                break
            if pending["status"] in {"done", "needs_ontology", "partial"}:
                raise AssertionError("A failed embedding request was reported as completed")
            time.sleep(1)
        else:
            raise TimeoutError("Embedding failure never reached the document list")
    finally:
        app.call("PUT", "/settings", json={**post_form, "embedding": emb})
    repaired = app.ready(failing["id"])
    assert repaired["active"] == failing["revision_id"] and repaired["processing"]["vectors"] > 0
    print(
        "A real embedding rejection blocked readiness, and the same upload recovered after configuration was restored.",
        flush=True,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True, help="Base URL of the empty, configured test workbench")
    args = parser.parse_args()
    live = Workbench(args.url)
    try:
        verify(live)
    finally:
        live.http.close()
