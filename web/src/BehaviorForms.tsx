import { useState, type FormEvent, type ReactNode } from "react";
import { Plus, Trash2 } from "lucide-react";
import {
  api,
  typeNames,
  type Condition,
  type Definition,
  type EventSpec,
  type Lifecycle,
  type ObjectType,
  type Property,
  type Rule,
  type Transition,
} from "./api";
import { Dialog, ErrorLine } from "./ui";

export const newId = (prefix: string) => prefix + "_" + crypto.randomUUID().slice(0, 8);
export const stateName = (life: Lifecycle, key: string) => life.state_names?.[key] || key;
export type BehaviorEdit =
  | { kind: "life"; obj: ObjectType }
  | {
      kind: "transition";
      obj: ObjectType;
      item?: Transition;
      from?: string;
      to?: string;
    }
  | { kind: "event"; obj?: ObjectType; owner: string }
  | { kind: "rule"; item?: Rule; owner: string };
type FormProps = {
  draft: Definition;
  apply: (d: Definition) => void;
  close: () => void;
};

function replaceObject(draft: Definition, obj: ObjectType): Definition {
  const objects = draft.objects || [];
  return {
    ...draft,
    objects: objects.some((o) => o.id === obj.id)
      ? objects.map((o) => (o.id === obj.id ? obj : o))
      : [...objects, obj],
  };
}

function EditorForm({
  title,
  onSave,
  onRemove,
  children,
  close,
  apply,
}: {
  title: string;
  onSave: () => Definition;
  onRemove?: () => Definition;
  children: ReactNode;
} & Pick<FormProps, "apply" | "close">) {
  const [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  async function save(build: () => Definition) {
    setBusy(true);
    try {
      apply(await api<Definition>("/ontology/validate", "POST", build()));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <Dialog title={title} close={close} wide>
      <form
        className="stack behavior-form"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          void save(onSave);
        }}
      >
        {children}
        <ErrorLine text={error} />
        <div className="actions">
          {onRemove && (
            <button type="button" disabled={busy} onClick={() => void save(onRemove)}>
              从草稿移除
            </button>
          )}
          <button className="primary" disabled={busy}>
            保存到草稿
          </button>
        </div>
      </form>
    </Dialog>
  );
}

function LifecycleForm({ obj, draft, ...rest }: FormProps & { obj: ObjectType }) {
  const [life, setLife] = useState<Lifecycle>(() =>
    structuredClone(
      obj.lifecycle || {
        states: ["initial"],
        state_names: { initial: "初始" },
        initial_state: "initial",
        transitions: [],
      },
    ),
  );
  const [message, setMessage] = useState("");
  function remove(state: string) {
    if (life.transitions?.some((t) => t.from_state === state || t.to_state === state)) {
      setMessage("请先编辑或移除连接到这个状态的转换。");
      return;
    }
    const states = life.states.filter((s) => s !== state);
    const names = { ...life.state_names };
    delete names[state];
    setLife({
      ...life,
      states,
      state_names: names,
      initial_state: life.initial_state === state ? states[0] || "" : life.initial_state,
    });
    setMessage("");
  }
  return (
    <EditorForm
      {...rest}
      title={obj.name + " · 管理状态"}
      onRemove={obj.lifecycle ? () => replaceObject(draft, { ...obj, lifecycle: null }) : undefined}
      onSave={() => replaceObject(draft, { ...obj, lifecycle: life })}
    >
      {life.states.map((id, i) => (
        <div className="behavior-fields" key={id}>
          <label>
            状态名称
            <input
              aria-label={"状态名称 " + (i + 1)}
              required
              maxLength={120}
              value={life.state_names?.[id] ?? id}
              onChange={(e) =>
                setLife({
                  ...life,
                  state_names: { ...life.state_names, [id]: e.target.value },
                })
              }
            />
            <small>{id}</small>
          </label>
          <label className="check">
            <input
              type="radio"
              name="initial-state"
              checked={life.initial_state === id}
              onChange={() => setLife({ ...life, initial_state: id })}
            />
            起点
          </label>
          <button type="button" aria-label={"移除状态 " + stateName(life, id)} onClick={() => remove(id)}>
            <Trash2 size={15} />
          </button>
        </div>
      ))}
      <button
        type="button"
        onClick={() => {
          const id = newId("state");
          setLife({
            ...life,
            initial_state: life.initial_state || id,
            states: [...life.states, id],
            state_names: { ...life.state_names, [id]: "" },
          });
        }}
      >
        <Plus size={15} />
        添加状态
      </button>
      <label>
        状态记录来源
        <select
          value={life.source_policy?.authority || "user"}
          onChange={(e) =>
            setLife({
              ...life,
              source_policy: {
                authority: e.target.value as "user" | "either" | "system",
              },
            })
          }
        >
          <option value="user">用户确认</option>
          <option value="system">系统记录</option>
          <option value="either">用户或系统记录</option>
        </select>
      </label>
      <ErrorLine text={message} />
    </EditorForm>
  );
}

function Choices({
  title,
  items,
  selected,
  change,
}: {
  title: string;
  items: { id: string; name: string }[];
  selected: string[];
  change: (ids: string[]) => void;
}) {
  return (
    <fieldset>
      <legend>{title}</legend>
      {items.length ? (
        items.map((item) => (
          <label key={item.id} className="check">
            <input
              type="checkbox"
              checked={selected.includes(item.id)}
              onChange={(e) =>
                change(e.target.checked ? [...selected, item.id] : selected.filter((id) => id !== item.id))
              }
            />
            {item.name}
          </label>
        ))
      ) : (
        <small>暂无可选项</small>
      )}
    </fieldset>
  );
}

function TransitionForm({
  edit,
  draft,
  ...rest
}: FormProps & { edit: Extract<BehaviorEdit, { kind: "transition" }> }) {
  const { obj, item } = edit,
    life = obj.lifecycle!;
  const [tr, setTr] = useState<Transition>(() =>
    structuredClone(
      item || {
        id: newId("transition"),
        name: "",
        from_state: edit.from || life.initial_state,
        to_state: edit.to || life.states.find((s) => s !== life.initial_state) || life.initial_state,
      },
    ),
  );
  const old = life.transitions || [];
  const save = (items: Transition[]) =>
    replaceObject(draft, {
      ...obj,
      lifecycle: { ...life, transitions: items },
    });
  const events = (draft.objects || []).filter(
    (o) => o.category === "event" && o.event_spec?.subject_type_id === obj.id,
  );
  return (
    <EditorForm
      {...rest}
      title={item ? "编辑状态转换" : "新增状态转换"}
      onSave={() => save(item ? old.map((t) => (t.id === item.id ? tr : t)) : [...old, tr])}
      onRemove={item ? () => save(old.filter((t) => t.id !== item.id)) : undefined}
    >
      <label>
        转换名称
        <input
          required
          maxLength={120}
          value={tr.name}
          onChange={(e) => setTr({ ...tr, name: e.target.value })}
        />
      </label>
      <div className="pair">
        {(["from_state", "to_state"] as const).map((k) => (
          <label key={k}>
            {k === "from_state" ? "起始状态" : "目标状态"}
            <select value={tr[k]} onChange={(e) => setTr({ ...tr, [k]: e.target.value })}>
              {life.states.map((s) => (
                <option key={s} value={s}>
                  {stateName(life, s)}
                </option>
              ))}
            </select>
          </label>
        ))}
      </div>
      <Choices
        title="前置规则"
        items={(draft.rules || []).filter((r) => r.object_type_id === obj.id)}
        selected={tr.rule_ids || []}
        change={(rule_ids) => setTr({ ...tr, rule_ids })}
      />
      <Choices
        title="转换需要的已确认事件"
        items={events}
        selected={tr.required_event_type_ids || []}
        change={(required_event_type_ids) => setTr({ ...tr, required_event_type_ids })}
      />
    </EditorForm>
  );
}

const defaultEventFields: Property[] = [
  { id: "event_id", name: "事件编号", type: "text" },
  { id: "subject_key", name: "主体标识", type: "text" },
  { id: "occurred_at", name: "发生时间", type: "datetime" },
];
function EventForm({
  edit,
  draft,
  ...rest
}: FormProps & { edit: Extract<BehaviorEdit, { kind: "event" }> }) {
  const [obj, setObj] = useState<ObjectType>(() =>
    structuredClone(
      edit.obj || {
        id: newId("event"),
        name: "",
        identity: "事件编号",
        category: "event",
        properties: defaultEventFields,
        event_spec: {
          subject_type_id: edit.owner,
          event_key_field: "event_id",
          subject_key_field: "subject_key",
          occurred_at_field: "occurred_at",
        },
      },
    ),
  );
  const spec = obj.event_spec!;
  const subjects = (draft.objects || []).filter((o) => o.category !== "event");
  const life = subjects.find((o) => o.id === spec.subject_type_id)?.lifecycle;
  function changeSpec(changes: Partial<EventSpec>) {
    setObj({ ...obj, event_spec: { ...spec, ...changes } });
  }
  const props = obj.properties || [];
  const roles = [
    ["event_key_field", "事件键", "text"],
    ["subject_key_field", "主体键", "text"],
    ["occurred_at_field", "发生时间字段", "datetime"],
  ] as const;
  const placement = spec.state_id
    ? "state:" + spec.state_id
    : spec.transition_id
      ? "transition:" + spec.transition_id
      : "";
  function changeProperty(i: number, changes: Partial<Property>) {
    setObj({
      ...obj,
      properties: props.map((p, j) => (i === j ? { ...p, ...changes } : p)),
    });
  }
  return (
    <EditorForm
      {...rest}
      title={edit.obj ? "编辑业务事件" : "新增业务事件"}
      onSave={() => replaceObject(draft, obj)}
      onRemove={
        edit.obj
          ? () => ({
              ...draft,
              objects: draft.objects?.filter((o) => o.id !== obj.id),
            })
          : undefined
      }
    >
      <div className="pair">
        <label>
          事件名称
          <input
            required
            maxLength={120}
            value={obj.name}
            onChange={(e) => setObj({ ...obj, name: e.target.value })}
          />
        </label>
        <label>
          事件主体
          <select
            value={spec.subject_type_id}
            onChange={(e) =>
              changeSpec({
                subject_type_id: e.target.value,
                state_id: null,
                transition_id: null,
              })
            }
          >
            {subjects.map((o) => (
              <option key={o.id} value={o.id}>
                {o.name}
              </option>
            ))}
          </select>
        </label>
      </div>
      <label>
        生命周期关联
        <select
          value={placement}
          onChange={(e) => {
            const [kind, id] = e.target.value.split(":");
            changeSpec({
              state_id: kind === "state" ? id : null,
              transition_id: kind === "transition" ? id : null,
            });
          }}
        >
          <option value="">通用事件</option>
          {life?.states.map((s) => (
            <option key={s} value={"state:" + s}>
              状态 · {stateName(life, s)}
            </option>
          ))}
          {life?.transitions?.map((t) => (
            <option key={t.id} value={"transition:" + t.id}>
              转换 · {t.name}
            </option>
          ))}
        </select>
      </label>
      <fieldset>
        <legend>事件属性</legend>
        {props.map((p, i) => (
          <div className="behavior-fields" key={i}>
            <label>
              属性名称
              <input
                required
                value={p.name}
                onChange={(e) => changeProperty(i, { name: e.target.value })}
              />
            </label>
            <label>
              属性标识
              <input required value={p.id} onChange={(e) => changeProperty(i, { id: e.target.value })} />
            </label>
            <label>
              类型
              <select
                value={p.type || "text"}
                onChange={(e) => changeProperty(i, { type: e.target.value })}
              >
                {Object.entries(typeNames).map(([id, n]) => (
                  <option key={id} value={id}>
                    {n}
                  </option>
                ))}
              </select>
            </label>
            <button
              type="button"
              aria-label={"移除属性 " + p.name}
              onClick={() => setObj({ ...obj, properties: props.filter((_, j) => j !== i) })}
            >
              <Trash2 size={15} />
            </button>
          </div>
        ))}
        <button
          type="button"
          onClick={() =>
            setObj({
              ...obj,
              properties: [...props, { id: newId("field"), name: "", type: "text" }],
            })
          }
        >
          <Plus size={15} />
          添加事件属性
        </button>
      </fieldset>
      <div className="behavior-fields">
        {roles.map(([key, label, type]) => (
          <label key={key}>
            {label}
            <select required value={spec[key]} onChange={(e) => changeSpec({ [key]: e.target.value })}>
              <option value="">选择属性</option>
              {props
                .filter((p) => (p.type || "text") === type)
                .map((p, i) => (
                  <option key={i} value={p.id}>
                    {p.name}
                  </option>
                ))}
            </select>
          </label>
        ))}
      </div>
    </EditorForm>
  );
}

const operatorNames: Record<string, string> = {
  eq: "等于",
  ne: "不等于",
  gt: "大于",
  gte: "大于等于",
  lt: "小于",
  lte: "小于等于",
  exists: "有值",
};
function typedCondition(c: Condition, properties: Property[]): Condition {
  if (c.operator === "exists") return { ...c, value: null };
  const type = properties.find((p) => p.id === c.field_id)?.type;
  if (type === "boolean") return { ...c, value: String(c.value) === "true" };
  if (type === "integer") {
    if (!/^-?\d+$/.test(String(c.value)) || !Number.isSafeInteger(Number(c.value)))
      throw new Error("请输入有效的整数条件值。");
    return { ...c, value: Number(c.value) };
  }
  return c;
}
function RuleForm({ edit, draft, ...rest }: FormProps & { edit: Extract<BehaviorEdit, { kind: "rule" }> }) {
  const [rule, setRule] = useState<Rule>(() =>
    structuredClone(
      edit.item || {
        id: newId("rule"),
        name: "",
        object_type_id: edit.owner,
        mode: "automatic",
        match: "all",
        conditions: [],
      },
    ),
  );
  const objects = draft.objects || [],
    properties = objects.find((o) => o.id === rule.object_type_id)?.properties || [];
  const rules = draft.rules || [],
    conditions = rule.conditions || [];
  function save() {
    const normalized = {
      ...rule,
      conditions: conditions.map((c) => typedCondition(c, properties)),
    };
    return {
      ...draft,
      rules: edit.item ? rules.map((r) => (r.id === rule.id ? normalized : r)) : [...rules, normalized],
    };
  }
  function patch(i: number, values: Partial<Condition>) {
    setRule({
      ...rule,
      conditions: conditions.map((c, j) => (j === i ? { ...c, ...values } : c)),
    });
  }
  const newValue = (id: string) => (properties.find((p) => p.id === id)?.type === "boolean" ? true : "");
  return (
    <EditorForm
      {...rest}
      title={edit.item ? "编辑业务规则" : "新增业务规则"}
      onSave={save}
      onRemove={edit.item ? () => ({ ...draft, rules: rules.filter((r) => r.id !== rule.id) }) : undefined}
    >
      <div className="pair">
        <label>
          规则名称
          <input required value={rule.name} onChange={(e) => setRule({ ...rule, name: e.target.value })} />
        </label>
        <label>
          适用对象
          <select
            value={rule.object_type_id}
            onChange={(e) =>
              setRule({
                ...rule,
                object_type_id: e.target.value,
                conditions: [],
              })
            }
          >
            {objects.map((o) => (
              <option key={o.id} value={o.id}>
                {o.name}
              </option>
            ))}
          </select>
        </label>
      </div>
      <div className="pair">
        <label>
          判断方式
          <select
            value={rule.mode || "automatic"}
            onChange={(e) => setRule({ ...rule, mode: e.target.value as Rule["mode"] })}
          >
            <option value="automatic">自动判断</option>
            <option value="manual">人工判断</option>
          </select>
        </label>
        <label>
          条件组合
          <select
            value={rule.match || "all"}
            onChange={(e) => setRule({ ...rule, match: e.target.value as Rule["match"] })}
          >
            <option value="all">满足全部条件</option>
            <option value="any">满足任一条件</option>
          </select>
        </label>
      </div>
      <fieldset>
        <legend>判断条件</legend>
        {conditions.map((c, i) => {
          const type = properties.find((p) => p.id === c.field_id)?.type || "text";
          return (
            <div className="behavior-fields" key={i}>
              <label>
                判断字段
                <select
                  value={c.field_id}
                  onChange={(e) =>
                    patch(i, {
                      field_id: e.target.value,
                      operator: "eq",
                      value: newValue(e.target.value),
                    })
                  }
                >
                  {properties.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                比较
                <select
                  value={c.operator}
                  onChange={(e) =>
                    patch(i, {
                      operator: e.target.value,
                      value: c.value ?? newValue(c.field_id),
                    })
                  }
                >
                  {Object.entries(operatorNames)
                    .filter(
                      ([k]) => !["text", "boolean"].includes(type) || ["eq", "ne", "exists"].includes(k),
                    )
                    .map(([k, n]) => (
                      <option key={k} value={k}>
                        {n}
                      </option>
                    ))}
                </select>
              </label>
              {c.operator !== "exists" && (
                <label>
                  条件值
                  {type === "boolean" ? (
                    <select
                      value={String(c.value)}
                      onChange={(e) => patch(i, { value: e.target.value === "true" })}
                    >
                      <option value="true">是</option>
                      <option value="false">否</option>
                    </select>
                  ) : (
                    <input
                      required
                      type={type === "date" ? "date" : "text"}
                      placeholder={type === "datetime" ? "2026-06-30T12:00:00+08:00" : undefined}
                      value={String(c.value ?? "")}
                      onChange={(e) => patch(i, { value: e.target.value })}
                    />
                  )}
                </label>
              )}
              <button
                type="button"
                aria-label={"移除条件 " + (i + 1)}
                onClick={() =>
                  setRule({
                    ...rule,
                    conditions: conditions.filter((_, j) => i !== j),
                  })
                }
              >
                <Trash2 size={15} />
              </button>
            </div>
          );
        })}
        <button
          type="button"
          disabled={!properties.length}
          onClick={() =>
            setRule({
              ...rule,
              conditions: [
                ...conditions,
                {
                  field_id: properties[0].id,
                  operator: "eq",
                  value: newValue(properties[0].id),
                },
              ],
            })
          }
        >
          <Plus size={15} />
          添加条件
        </button>
      </fieldset>
      <label>
        判断说明
        <textarea
          value={rule.explanation || ""}
          onChange={(e) => setRule({ ...rule, explanation: e.target.value })}
        />
      </label>
    </EditorForm>
  );
}

export function BehaviorForm({ edit, ...props }: FormProps & { edit: BehaviorEdit }) {
  switch (edit.kind) {
    case "life":
      return <LifecycleForm {...props} obj={edit.obj} />;
    case "transition":
      return <TransitionForm {...props} edit={edit} />;
    case "event":
      return <EventForm {...props} edit={edit} />;
    case "rule":
      return <RuleForm {...props} edit={edit} />;
  }
}
