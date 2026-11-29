"""The object, property and directed relation contracts from Ontorbit's model."""

from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_serializer, model_validator

from .common import Contract

Identifier = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_.-]{0,79}$")]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
ValueType = Literal["text", "decimal", "integer", "boolean", "date", "datetime"]


class SourcePolicy(Contract):
    authority: Literal["user", "system", "either"] = "user"


class Property(Contract):
    id: Identifier
    name: Name
    type: ValueType = "text"
    description: str = Field(default="", max_length=500)
    unit: str | None = None
    currency: str | None = None
    basis: Literal["actual", "requested", "planned", "approved", "forecast", "requirement"] = "actual"
    source_policy: SourcePolicy = Field(default_factory=SourcePolicy)


class Lifecycle(Contract):
    states: list[Identifier]
    # Stable keys remain the values stored in facts, transitions and source bindings.
    # Names are presentation metadata; renaming one must never rewrite those keys.
    state_names: dict[
        Identifier, Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    ] = Field(default_factory=dict)
    initial_state: Identifier
    transitions: list["Transition"] = Field(default_factory=list)
    source_policy: SourcePolicy = Field(default_factory=SourcePolicy)

    @model_validator(mode="after")
    def valid_names(self):
        if set(self.state_names) - set(self.states):
            raise ValueError("状态名称引用了不存在的状态")
        names = [self.state_name(state) for state in self.states]
        if len(names) != len(set(names)):
            raise ValueError("同一对象的状态名称不能重复，请使用便于区分的名称")
        return self

    def state_name(self, state):
        return self.state_names.get(state, state)

    @model_serializer(mode="wrap")
    def preserve_legacy_shape(self, handler):
        value = handler(self)
        # Do not change serialization/hashes of saved versions without names.
        if not self.state_names:
            value.pop("state_names", None)
        return value


class Transition(Contract):
    id: Identifier
    name: str
    from_state: Identifier
    to_state: Identifier
    rule_ids: list[Identifier] = Field(default_factory=list)
    required_event_type_ids: list[Identifier] = Field(
        default_factory=list, exclude_if=lambda value: not value
    )
    # Legacy metadata, retained for old snapshots. All state writes continue to
    # use the shared preview/confirmation contract; this is not an auto-run flag.
    requires_confirmation: bool = True


class EventSpec(Contract):
    event_key_field: Identifier
    subject_type_id: Identifier
    subject_key_field: Identifier
    occurred_at_field: Identifier
    transition_id: Identifier | None = Field(default=None, exclude_if=lambda value: value is None)
    state_id: Identifier | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def exclusive_lifecycle_placement(self):
        if self.transition_id and self.state_id:
            raise ValueError("事件不能同时关联状态转换与状态阶段")
        return self


class Condition(Contract):
    field_id: Identifier
    operator: Literal["eq", "ne", "gt", "gte", "lt", "lte", "exists"]
    value: str | int | float | bool | None = None


class Rule(Contract):
    id: Identifier
    name: str
    object_type_id: Identifier
    mode: Literal["automatic", "manual"] = "automatic"
    match: Literal["all", "any"] = "all"
    conditions: list[Condition] = Field(default_factory=list)
    explanation: str = ""


class ObjectType(Contract):
    id: Identifier
    name: Name
    identity: str = Field(default="名称", min_length=1, max_length=500)
    definition: str = Field(default="", max_length=2000)
    category: Literal["object", "event"] = "object"
    lifecycle: Lifecycle | None = None
    event_spec: EventSpec | None = None
    properties: list[Property] = Field(default_factory=list, max_length=80)


class RelationType(Contract):
    id: Identifier
    name: Name
    source: Identifier
    target: Identifier
    cardinality: Literal["one_one", "one_many", "many_one", "many_many"] = "many_many"


class ModelDefinition(Contract):
    objects: list[ObjectType] = Field(default_factory=list, max_length=100)
    relations: list[RelationType] = Field(default_factory=list, max_length=250)
    rules: list[Rule] = Field(default_factory=list, max_length=500)

    @model_validator(mode="after")
    def valid_references(self):
        def unique(items, label):
            if len({item.id for item in items}) != len(items):
                raise ValueError(f"{label} ID 重复")

        unique(self.objects, "对象")
        unique(self.relations, "关系")
        unique(self.rules, "规则")
        objects = {o.id: o for o in self.objects}
        rules = {r.id: r for r in self.rules}
        for obj in self.objects:
            unique(obj.properties, f"{obj.name}属性")
            if obj.category == "event" and not obj.event_spec:
                raise ValueError("业务事件须配置主体、事件键、主体键及发生时间")
            if obj.lifecycle and any(p.id == "lifecycle_state" for p in obj.properties):
                raise ValueError("lifecycle_state 为状态字段保留标识")
            if obj.event_spec:
                spec = obj.event_spec
                fields = {p.id: p for p in obj.properties}
                if (
                    obj.category != "event"
                    or len({spec.event_key_field, spec.subject_key_field, spec.occurred_at_field}) != 3
                    or spec.subject_type_id not in objects
                    or any(
                        k not in fields
                        for k in (spec.event_key_field, spec.subject_key_field, spec.occurred_at_field)
                    )
                    or fields[spec.event_key_field].type != "text"
                    or fields[spec.subject_key_field].type != "text"
                    or fields[spec.occurred_at_field].type != "datetime"
                    or fields[spec.occurred_at_field].basis != "actual"
                ):
                    raise ValueError("事件须明确定义事件键/主体键文字字段、带时区发生时间及主体类型")
                subject = objects[spec.subject_type_id]
                if spec.transition_id and not (
                    subject.lifecycle
                    and any(t.id == spec.transition_id for t in subject.lifecycle.transitions)
                ):
                    raise ValueError("事件关联的状态转换不存在")
                if spec.state_id and not (subject.lifecycle and spec.state_id in subject.lifecycle.states):
                    raise ValueError("事件关联的状态不存在")
            if obj.lifecycle:
                life = obj.lifecycle
                if len(life.states) != len(set(life.states)) or life.initial_state not in life.states:
                    raise ValueError("状态定义或初始状态无效")
                unique(life.transitions, "转换")
                for t in life.transitions:
                    if t.from_state not in life.states or t.to_state not in life.states:
                        raise ValueError("转换引用未知状态")
                    if any(r not in rules or rules[r].object_type_id != obj.id for r in t.rule_ids):
                        raise ValueError("转换引用未知或跨对象规则")
                    for eid in t.required_event_type_ids:
                        event = objects.get(eid)
                        if (
                            not event
                            or event.category != "event"
                            or not event.event_spec
                            or event.event_spec.subject_type_id != obj.id
                        ):
                            raise ValueError("转换引用未知或跨主体的业务事件")
        for relation in self.relations:
            if relation.source not in objects or relation.target not in objects:
                raise ValueError("关系端点不存在")
        from .values import canonical

        for rule in self.rules:
            if rule.object_type_id not in objects:
                raise ValueError("规则适用对象不存在")
            fields = {p.id: p for p in objects[rule.object_type_id].properties}
            if rule.mode == "automatic" and not rule.conditions:
                raise ValueError("自动规则必须有可执行条件")
            for condition in rule.conditions:
                prop = fields.get(condition.field_id)
                if not prop:
                    raise ValueError("规则字段不存在")
                if condition.operator != "exists":
                    if prop.type in {"text", "boolean"} and condition.operator not in {"eq", "ne"}:
                        raise ValueError("文本/真假字段仅支持相等判断")
                    value = condition.value
                    if prop.type == "decimal" and type(value) is float:
                        value = str(value)
                    condition.value = canonical(prop, value)
        return self


STARTER = ModelDefinition.model_validate(
    {
        "objects": [
            {
                "id": "Project",
                "name": "项目",
                "properties": [{"id": "delivery_date", "name": "交付日期", "type": "date"}],
            },
            {"id": "Organization", "name": "机构", "properties": [{"id": "location", "name": "所在地"}]},
        ],
        "relations": [{"id": "leads", "name": "负责", "source": "Organization", "target": "Project"}],
    }
)
