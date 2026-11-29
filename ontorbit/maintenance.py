"""All personal workspace maintenance triggers feed the same versioned, evidence-backed review queue."""

import operator
from datetime import date, datetime
from decimal import Decimal

from psycopg.types.json import Jsonb

from . import graph, model_service
from .contracts.common import fingerprint
from .db import current_model, queue, uid, workspace
from .errors import DomainError
from .knowledge import objects


def options(settings):
    return {**model_service.Maintenance().model_dump(), **settings["services"].get("maintenance", {})}


def trigger(db, reason, revision=None, version=None):
    settings = workspace(db, lock=True)
    cfg = options(settings)
    if reason == "withdrawal":
        retired = db.execute(
            """UPDATE facts SET status='withdrawn' WHERE status IN ('accepted','candidate')
            AND unit_id IN (SELECT id FROM passages WHERE revision_id=%s) RETURNING id""",
            (revision,),
        ).fetchall()
        graph.changed(db, [row["id"] for row in retired])
        queue(db, revision, "cleanup", trigger=reason)
        return
    if (reason == "reversion" and not cfg["auto_on_reversion"]) or (
        reason == "business_event" and not cfg["event_cascade_enabled"]
    ):
        return
    if (
        reason not in {"dialogue", "webhook", "business_event", "gap_fill", "manual"}
        and not settings["auto_extract"]
    ):
        return
    version = version or current_model(db)["version"]
    rows = (
        [revision]
        if revision
        else [
            r["active"]
            for r in db.execute("SELECT active FROM documents WHERE NOT archived AND active IS NOT NULL")
        ]
    )
    for rev in rows:
        queue(db, rev, "facts", version, trigger=reason)
    return len(rows)


def ingest(db, name, content, *, document=None, origin="upload", delivery_key=None):
    workspace(db, lock=True)
    if delivery_key:
        previous = db.execute(
            """SELECT d.id,d.latest,r.object_key FROM documents d JOIN revisions r ON r.id=d.latest
            WHERE d.delivery_key=%s""",
            (delivery_key,),
        ).fetchone()
        if previous:
            from hashlib import sha256

            if previous["object_key"].rsplit("/", 1)[-1] != sha256(content).hexdigest():
                raise DomainError("delivery_conflict", "相同投递编号对应不同原文。", 409)
            return {"id": previous["id"], "revision_id": previous["latest"], "status": "already_received"}
    reason = origin
    if document:
        if not db.execute(
            "SELECT id FROM documents WHERE id=%s AND NOT archived FOR UPDATE", (document,)
        ).fetchone():
            raise DomainError("missing_doc", "资料不存在或已归档。", 404)
        reason = "reversion"
    else:
        document = uid()
        db.execute(
            "INSERT INTO documents(id,name,origin,delivery_key) VALUES (%s,%s,%s,%s)",
            (document, name, origin, delivery_key),
        )
    revision = uid()
    key = objects.put("originals", revision, content, "application/octet-stream")
    db.execute(
        """INSERT INTO revisions(id,document_id,number,filename,object_key,size)
        SELECT %s,%s,COALESCE(max(number),0)+1,%s,%s,%s FROM revisions WHERE document_id=%s""",
        (revision, document, name, key, len(content), document),
    )
    db.execute("UPDATE documents SET latest=%s WHERE id=%s", (revision, document))
    queue(db, revision, "index", trigger=reason)
    return {"id": document, "revision_id": revision, "status": "queued"}


def statement(db, kind, text, key=None):
    if kind == "business_event" and not options(workspace(db))["event_cascade_enabled"]:
        raise DomainError("events_disabled", "业务事件触发尚未启用。", 409)
    label = {"dialogue": "对话陈述", "business_event": "业务事件", "webhook": "Webhook 陈述"}[kind]
    return ingest(
        db,
        label + ".txt",
        text.strip().encode(),
        origin=kind,
        delivery_key=fingerprint([kind, key]) if key else None,
    )


def confirmed_event(db, candidate):
    model = current_model(db)
    typ = next((o for o in model["definition"]["objects"] if o["id"] == candidate["object_type"]), {})
    spec = typ.get("event_spec")
    if not spec or not options(workspace(db))["event_cascade_enabled"]:
        return
    fields = {spec[k] for k in ("event_key_field", "subject_key_field", "occurred_at_field")}
    records = db.execute(
        """SELECT f.id,f.field,f.value,p.revision_id FROM facts f JOIN passages p ON p.id=f.unit_id
        JOIN documents d ON d.active=p.revision_id WHERE NOT d.archived AND f.status='accepted'
        AND f.object_type=%s AND f.subject=%s AND f.field=ANY(%s) ORDER BY f.id""",
        (typ["id"], candidate["subject"], list(fields)),
    ).fetchall()
    values = {r["field"]: r["value"] for r in records}
    if set(values) != fields or values[spec["event_key_field"]] != candidate["subject"]:
        return
    key = fingerprint([model["version"], [r["id"] for r in records]])
    if not db.execute(
        """INSERT INTO event_cascades(evidence_key,event_type,event_subject)
            VALUES (%s,%s,%s) ON CONFLICT DO NOTHING RETURNING evidence_key""",
        (key, typ["id"], candidate["subject"]),
    ).fetchone():
        return
    revisions = {r["revision_id"] for r in records}
    revisions.update(
        r["revision_id"]
        for r in db.execute(
            """SELECT DISTINCT p.revision_id FROM facts f
        JOIN passages p ON p.id=f.unit_id JOIN documents d ON d.active=p.revision_id
        WHERE NOT d.archived AND f.status='accepted' AND f.object_type=%s AND f.subject=%s""",
            (spec["subject_type_id"], str(values[spec["subject_key_field"]])),
        )
    )
    for rev in revisions:
        trigger(db, "business_event", rev)


def rule_outcome(rule, fields, values):
    if rule.get("mode") == "manual":
        return "manual_review"
    outcomes = []
    for cond in rule.get("conditions", []):
        field = cond["field_id"]
        if field not in values:
            outcomes.append("unknown")
            continue
        if cond["operator"] == "exists":
            outcomes.append("passed")
            continue
        left, right = values[field], cond["value"]
        if fields[field].get("type") in {"integer", "decimal"}:
            left, right = Decimal(str(left)), Decimal(str(right))
        elif fields[field].get("type") == "datetime":
            left, right = datetime.fromisoformat(left), datetime.fromisoformat(right)
        test = {
            "eq": operator.eq,
            "ne": operator.ne,
            "lt": operator.lt,
            "lte": operator.le,
            "gt": operator.gt,
            "gte": operator.ge,
        }[cond["operator"]]
        outcomes.append("passed" if test(left, right) else "failed")
    all_needed = rule.get("match", "all") == "all"
    decisive = "failed" if all_needed else "passed"
    if decisive in outcomes:
        return decisive
    if "unknown" in outcomes:
        return "unknown"
    return "passed" if all_needed else "failed"


def inspect(db, *, fill=False):
    from .knowledge.search import find

    model = current_model(db)["definition"]
    records = db.execute("""SELECT f.kind,f.object_type,f.subject,f.field,f.value FROM facts f JOIN passages p ON p.id=f.unit_id
        JOIN documents d ON d.active=p.revision_id WHERE NOT d.archived AND f.status='accepted'""").fetchall()
    known = {}
    targets = {r["id"]: r["target"] for r in model.get("relations", [])}
    for r in records:
        attributes = known.setdefault((r["object_type"], r["subject"]), {})
        if r["kind"] == "relation":
            known.setdefault((targets[r["field"]], r["value"]), {})
        else:
            attributes[r["field"]] = r["value"]
    gaps, dates, rules, revisions = [], [], [], set()
    for obj in model.get("objects", []):
        required = {
            c.get("field_id")
            for rule in model.get("rules", [])
            if rule["object_type_id"] == obj["id"]
            for c in rule.get("conditions", [])
        }
        for (type_id, subject), values in known.items():
            if type_id != obj["id"]:
                continue
            fields = {p["id"]: p for p in obj.get("properties", [])}
            for rule in model.get("rules", []):
                if rule["object_type_id"] == type_id:
                    rules.append(
                        {
                            "subject": subject,
                            "rule": rule["name"],
                            "outcome": rule_outcome(rule, fields, values),
                        }
                    )
            for prop in fields.values():
                value = values.get(prop["id"])
                if value is None and (prop["id"] in required or prop.get("required") or len(values) < 3):
                    gaps.append({"subject": subject, "field": prop["name"]})
                    if fill:
                        revisions.update(
                            hit["revision_id"]
                            for hit in find(db, subject + " " + prop["name"])[:4]
                            if subject in hit["body"]
                        )
                if (
                    prop.get("type") in {"date", "datetime"}
                    and prop.get("basis") in {"planned", "forecast", "requirement"}
                    and not any(w in prop["id"].lower() for w in ("start", "begin"))
                    and not any(w in prop["name"] for w in ("开始", "启动", "起始"))
                    and isinstance(value, str)
                    and value[:10] < date.today().isoformat()
                ):
                    dates.append({"subject": subject, "field": prop["name"], "value": value})
    for rev in revisions:
        trigger(db, "gap_fill", rev)
    return {"gaps": gaps, "past_dates": dates, "rules": rules, "queued": len(revisions)}


def scheduled(db):
    cfg = options(workspace(db))
    if not cfg["schedule_enabled"]:
        return
    due = db.execute(
        """UPDATE maintenance_clock SET next_check=now()+(%s * interval '1 second')
        WHERE id=1 AND next_check<=now() RETURNING id""",
        (cfg["schedule_interval_seconds"],),
    ).fetchone()
    if due:
        outcome = inspect(db)
        db.execute(
            "UPDATE maintenance_clock SET last_check=%s,checked_at=now() WHERE id=1", (Jsonb(outcome),)
        )
