from copy import deepcopy

from psycopg.types.json import Jsonb
from pydantic import Field, ValidationError

from . import facts, graph
from .contracts.common import Contract
from .contracts.model import EventSpec, ModelDefinition, ObjectType, Rule
from .db import connect, current_model, queue, workspace
from .errors import DomainError
from .model_service import complete


class Draft(Contract):
    base_version: int = Field(ge=1)
    definition: ModelDefinition


class Assistant(Draft):
    instruction: str = Field(min_length=1, max_length=5000)
    document_id: str | None = None


def queue_current(db, version):
    for row in db.execute("SELECT active FROM documents WHERE NOT archived AND active IS NOT NULL"):
        queue(db, row["active"], "facts", version)


def check_reserved_field(previous, definition):
    # Older community models could use this name before lifecycle modelling existed.
    legacy = {
        o["id"]
        for o in previous.get("objects", [])
        if any(p["id"] == "lifecycle_state" for p in o.get("properties", []))
    }
    if any(
        o.id not in legacy and any(p.id == "lifecycle_state" for p in o.properties)
        for o in definition.objects
    ):
        raise DomainError("reserved_field", "lifecycle_state 为状态字段保留标识。", 422)


def publish(form):
    with connect() as db:
        settings = workspace(db, lock=True)
        current = current_model(db)
        if current["version"] != form.base_version:
            raise DomainError("model_changed", "另一处已发布了新版本，请刷新后重新编辑。")
        check_reserved_field(current["definition"], form.definition)
        definition = form.definition.model_dump(mode="json", exclude_defaults=True)
        if definition == current["definition"]:
            return current
        facts.check_compatible(db, ModelDefinition.model_validate(current["definition"]), form.definition)
        version = current["version"] + 1
        result = db.execute(
            "INSERT INTO ontology(version,definition) VALUES (%s,%s) RETURNING *",
            (version, Jsonb(definition)),
        ).fetchone()
        db.execute("UPDATE facts SET status='obsolete' WHERE status='candidate'")
        # A published display-name change also updates already accepted graph entities and edges.
        graph.changed(db, [r["id"] for r in db.execute("SELECT id FROM facts WHERE status='accepted'")])
        if settings["auto_extract"]:
            queue_current(db, version)
        return result


ASSIST = """你是 Ontorbit 本体建模助手。把要求翻译成一个 JSON 建模补丁，只返回新增或扩展的定义。
顶层结构固定为 {"objects":[],"relations":[],"rules":[]}。现有对象按草稿的英文 id 匹配，只填 id 和新增内容。
新增对象与属性须有英文 id、中文 name。属性类型为 text/integer/decimal/boolean/date/datetime。
关系有 id、name、source、target 和 cardinality（one_one/one_many/many_one/many_many）。
新建转换时，把需要新建的规则和验收事件直接写在转换内部，如下例。系统按所属转换绑定，不用在其他数组重复它们。
{"objects":[{"id":"Device","name":"设备","properties":[{"id":"checked","name":"检查通过","type":"boolean"}],
 "lifecycle":{"states":["idle","active"],"state_names":{"idle":"待启用","active":"运行中"},"initial_state":"idle",
 "transitions":[{"id":"activate","name":"启用","from_state":"idle","to_state":"active",
 "rules":[{"id":"ready","name":"设备通过检查","conditions":[{"field_id":"checked","operator":"eq","value":true}]}],
 "required_events":[{"id":"TestRun","name":"试运行"}]}]}}],"relations":[],"rules":[]}
required_events 里的新事件自动具备三个字段 event_id、subject_key、occurred_at，分别记录事件键、主体键、带时区的发生时间。
需要给这三项改显示名，可用 properties 按相同 id 补充 name，也可添加业务属性。现有规则和事件用 rule_ids、required_event_type_ids 引用。
要独立建事件时，在 objects 添加 category="event"、properties 和 event_spec。event_spec 必须有 event_key_field、subject_type_id、
subject_key_field、occurred_at_field。事件挂状态用 state_id，挂转换用 transition_id，通用事件省略两者。
规则 mode 支持 automatic/manual，match 支持 all/any，operator 支持 eq/ne/gt/gte/lt/lte/exists。
exists 只需 field_id 和 operator。无需建模的数组可留空。"""


def extend_by_id(target, additions):
    known = {item["id"] for item in target}
    for item in additions:
        if item["id"] not in known:
            target.append(item)
            known.add(item["id"])


def inline_event(event, owner, transition, objects):
    event.setdefault("category", "event")
    spec = event.setdefault("event_spec", {})
    for key in EventSpec.model_fields:
        if key in event:
            value = event.pop(key)
            if key in spec and spec[key] != value:
                raise DomainError("invalid_draft", "事件字段的两处定义不一致。", 502)
            spec[key] = value
    spec.setdefault("subject_type_id", owner)
    spec.setdefault("transition_id", transition)
    properties = event.setdefault("properties", [])
    for role, default_id, label, kind in (
        ("event_key_field", "event_id", "事件编号", "text"),
        ("subject_key_field", "subject_key", "主体标识", "text"),
        ("occurred_at_field", "occurred_at", "发生时间", "datetime"),
    ):
        key = spec.setdefault(role, default_id)
        prop = next((p for p in properties if p["id"] == key), None)
        if prop is None:
            properties.append({"id": key, "name": label, "type": kind})
        else:
            prop.setdefault("type", kind)
    typed = ObjectType.model_validate(event)
    # A provider may repeat the very same declaration both inline and at the top level.
    # Merge only identical definitions, preserving the standalone object's explicit ID.
    for existing in objects:
        ref = existing.get("event_spec") or {}
        if existing.get("name") != event["name"] or not ref or ref.get("state_id"):
            continue
        placed = {**ref, "transition_id": ref.get("transition_id") or transition}
        if ObjectType.model_validate({**existing, "id": event["id"], "event_spec": placed}) == typed:
            existing["event_spec"] = placed
            return existing["id"]
    objects.append(event)
    return event["id"]


def expand_transition_items(objects, rules):
    """A rule/event authored inside a transition has an explicit owner and attachment."""
    for obj in list(objects):
        for transition in (obj.get("lifecycle") or {}).get("transitions", []):
            for rule in transition.pop("rules", []):
                rule.setdefault("object_type_id", obj["id"])
                existing = next((item for item in rules if item["id"] == rule["id"]), None)
                if existing is None:
                    rules.append(rule)
                elif Rule.model_validate({**rule, **existing}) == Rule.model_validate({**existing, **rule}):
                    existing.update(rule)
                else:
                    raise DomainError("invalid_draft", "同一规则的两处定义不一致。", 502)
                ids = transition.setdefault("rule_ids", [])
                if rule["id"] not in ids:
                    ids.append(rule["id"])
            for event in transition.pop("required_events", []):
                key = inline_event(event, obj["id"], transition["id"], objects)
                ids = transition.setdefault("required_event_type_ids", [])
                if key not in ids:
                    ids.append(key)


def merge_suggestion(draft, reply):
    # Some providers group authored events or lifecycles separately. Resolve only explicit owners.
    reply = deepcopy(reply)
    extra = set(reply) - {"objects", "events", "lifecycles", "relations", "rules"}
    if extra:
        raise DomainError("invalid_draft", "建模建议包含未知的顶层字段：" + "、".join(sorted(extra)), 502)
    events = reply.get("events", [])
    if any(
        not isinstance(e, dict) or e.get("category") != "event" or not e.get("event_spec") for e in events
    ):
        raise DomainError("invalid_draft", "模型生成的业务事件缺少事件类型或主体与字段定义。", 502)
    by_type = {o["id"]: o for o in draft.setdefault("objects", [])}
    additions = [*reply.get("objects", []), *events]
    grouped = reply.get("lifecycles", [])
    if isinstance(grouped, dict):
        grouped = [{"object_type_id": owner, "lifecycle": life} for owner, life in grouped.items()]
    owners = set(by_type) | {obj["id"] for obj in additions}
    for entry in grouped:
        life = dict(entry)
        owner = life.pop("object_type_id", None) or life.pop("object_id", None)
        if owner not in owners:
            raise DomainError(
                "invalid_draft", "独立生命周期须用 object_type_id 引用已有或本次新增的对象。", 502
            )
        additions.append({"id": owner, "lifecycle": life.get("lifecycle", life)})
    expand_transition_items(additions, reply.setdefault("rules", []))
    for obj in additions:
        if obj["id"] not in by_type:
            draft["objects"].append(obj)
            by_type[obj["id"]] = obj
            continue
        target = by_type[obj["id"]]
        extend_by_id(target.setdefault("properties", []), obj.get("properties", []))
        incoming = obj.get("lifecycle")
        if incoming and not target.get("lifecycle"):
            target["lifecycle"] = incoming
        elif incoming:
            life = target["lifecycle"]
            known = set(life["states"])
            for state in incoming.get("states", []):
                if state not in known:
                    life["states"].append(state)
                    known.add(state)
                    if state in incoming.get("state_names", {}):
                        life.setdefault("state_names", {})[state] = incoming["state_names"][state]
            transitions = life.setdefault("transitions", [])
            for tr in incoming.get("transitions", []):
                existing = next((t for t in transitions if t["id"] == tr["id"]), None)
                if existing is None:
                    transitions.append(tr)
                else:
                    for key in ("rule_ids", "required_event_type_ids"):
                        if tr.get(key):
                            existing[key] = list(dict.fromkeys([*existing.get(key, []), *tr[key]]))
        if obj.get("event_spec") and target.get("event_spec"):
            current = target["event_spec"]
            if not (current.get("state_id") or current.get("transition_id")):
                current.update(
                    {
                        k: obj["event_spec"][k]
                        for k in ("state_id", "transition_id")
                        if obj["event_spec"].get(k)
                    }
                )
    for key in ("relations", "rules"):
        extend_by_id(draft.setdefault(key, []), reply.get(key, []))
    return ModelDefinition.model_validate(draft)


def assist(form):
    with connect() as db:
        settings, current = workspace(db), current_model(db)
        if current["version"] != form.base_version:
            raise DomainError("model_changed", "本体已有新版本，请刷新后再生成建议。")
        passages = []
        if form.document_id:
            passages = [
                r["body"][:2200]
                for r in db.execute(
                    """SELECT p.body FROM passages p
                JOIN documents d ON d.active=p.revision_id WHERE d.id=%s AND NOT d.archived ORDER BY p.page LIMIT 5""",
                    (form.document_id,),
                )
            ]
            if not passages:
                raise DomainError("no_document", "所选资料暂无可读原文。", 422)
    payload = {
        "instruction": form.instruction,
        "draft": form.definition.model_dump(exclude_defaults=True),
        "passages": passages,
    }
    first_issue = None
    for attempt in range(2):
        reply = None
        try:
            reply = complete(settings, ASSIST, payload)
            updated = validated_suggestion(form, current["definition"], reply)
            return {
                "base_version": form.base_version,
                "definition": updated.model_dump(exclude_defaults=True),
                "first_validation_issue": first_issue,
            }
        except DomainError as exc:
            if exc.code not in {"invalid_draft", "invalid_model_reply", "reserved_field"}:
                raise
            if attempt:
                raise DomainError("invalid_draft", f"重新生成后仍未通过校验。{exc.detail}", 502) from None
            first_issue = exc.detail
            payload["correction"] = {
                "error": exc.detail,
                "previous": reply,
                "instruction": "修正此错误，重新输出一个完整、合法的 JSON 建模建议。",
            }


def validated_suggestion(form, previous, reply):
    try:
        updated = merge_suggestion(form.definition.model_dump(exclude_defaults=True), reply)
        check_reserved_field(previous, updated)
        if updated == form.definition:
            raise DomainError("no_suggestion", "模型没有提出可加入草稿的变更，可以补充具体例子。", 422)
        return updated
    except ValidationError as exc:
        issue = exc.errors(include_input=False, include_url=False)[0]
        field = ".".join(map(str, issue["loc"]))
        detail = issue["msg"].removeprefix("Value error, ")
        raise DomainError(
            "invalid_draft", f"模型建议未通过本体校验。{field} {detail}".strip(), 502
        ) from None
    except (TypeError, KeyError, AttributeError):
        raise DomainError("invalid_draft", "模型建议未通过本体校验，请修改说明后重试。", 502) from None
