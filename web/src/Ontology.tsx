import { useEffect, useState, type FormEvent } from "react";
import {
  Background,
  Handle,
  MarkerType,
  Position,
  ReactFlow,
  useNodesInitialized,
  useNodesState,
  useReactFlow,
  type Node,
  type NodeProps,
} from "@xyflow/react";
import { Boxes, GitBranch, Plus, Sparkles } from "lucide-react";
import {
  api,
  cardinalities,
  typeNames,
  useResource,
  type Definition,
  type Doc,
  type ObjectType,
  type Relation,
  type Ref,
  type Source,
  type Snapshot,
} from "./api";
import { CanvasTools, diagramAria, semanticEdgeTypes, type OntologyEdge } from "./OntologyCanvas";
import { Dialog, ErrorLine } from "./ui";
import { Behavior, type BehaviorTab } from "./Behavior";

type ObjectNode = Node<{ obj: ObjectType }, "object">;
function ModelNode({ data }: NodeProps<ObjectNode>) {
  const obj = data.obj;
  return (
    <div className="object-node">
      <Handle type="target" position={Position.Left} />
      <div className="node-title">
        <Boxes size={16} />
        <b>{obj.name}</b>
      </div>
      <code>{obj.id}</code>
      <div className="node-fields">
        {(obj.properties || []).slice(0, 5).map((p) => (
          <div key={p.id}>
            <span>{p.name}</span>
            <small>{typeNames[p.type || "text"]}</small>
          </div>
        ))}
        {!obj.properties?.length && <small>暂无属性</small>}
        {(obj.properties?.length || 0) > 5 && <small>另有 {obj.properties!.length - 5} 个属性</small>}
      </div>
      <Handle type="source" position={Position.Right} />
    </div>
  );
}
const types = { object: ModelNode };
function FitModel({ count }: { count: number }) {
  const measured = useNodesInitialized(),
    flow = useReactFlow();
  useEffect(() => {
    if (count && measured) void flow.fitView({ maxZoom: 1, padding: 0.22 });
  }, [count, measured, flow]);
  return null;
}
const layoutKey = "ontorbit-community:canvas";
function loadPositions(): Record<string, { x: number; y: number }> {
  try {
    return JSON.parse(localStorage.getItem(layoutKey) || "{}");
  } catch {
    return {};
  }
}
type Editor =
  | { kind: "object"; original?: string; obj: ObjectType }
  | { kind: "relation"; original?: string; rel: Relation };
const newObj = (): ObjectType => ({
  id: "",
  name: "",
  identity: "名称",
  properties: [],
});
const emptyRel = (d: Definition, from?: string, to?: string): Relation => ({
  id: "",
  name: "",
  source: from || d.objects?.[0]?.id || "",
  target: to || d.objects?.[1]?.id || d.objects?.[0]?.id || "",
  cardinality: "many_many",
});

type OpenSource = (ref: Ref) => void;
export function Ontology({ read }: { read: OpenSource }) {
  const first = useResource<Snapshot>("/ontology");
  if (!first.data)
    return (
      <>
        <h1>本体模型</h1>
        <ErrorLine text={first.error} />
      </>
    );
  return <EditorPage initial={first.data} read={read} />;
}

function EditorPage({ initial, read }: { initial: Snapshot; read: OpenSource }) {
  const [tab, setTab] = useState<"对象与关系" | BehaviorTab>("对象与关系");
  const [saved, setSaved] = useState(initial);
  const [draft, setDraft] = useState<Definition>(() => {
    try {
      const item = JSON.parse(sessionStorage.getItem("ontorbit-community:draft") || "null");
      if (item?.version === initial.version) return item.definition;
    } catch {
      /* use server version */
    }
    return initial.definition;
  });
  const [nodes, setNodes, onNodesChange] = useNodesState<ObjectNode>([]);
  const [editor, setEditor] = useState<Editor | null>(null),
    [assistant, setAssistant] = useState(!!new URLSearchParams(location.hash.split("?")[1]).get("document"));
  const [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [note, setNote] = useState("");
  const dirty = JSON.stringify(draft) !== JSON.stringify(saved.definition);
  useEffect(() => {
    const pos = loadPositions();
    setNodes(
      (draft.objects || []).map((obj, i) => ({
        id: obj.id,
        type: "object",
        data: { obj },
        position: pos[obj.id] || {
          x: 48 + (i % 3) * 325,
          y: 64 + Math.floor(i / 3) * 215,
        },
      })),
    );
    if (dirty)
      sessionStorage.setItem(
        "ontorbit-community:draft",
        JSON.stringify({ version: saved.version, definition: draft }),
      );
    else sessionStorage.removeItem("ontorbit-community:draft");
  }, [draft, saved.version, dirty, setNodes]);

  const editObject = (obj: ObjectType) =>
    setEditor({ kind: "object", original: obj.id, obj: structuredClone(obj) });
  const editRel = (rel: Relation) => setEditor({ kind: "relation", original: rel.id, rel: { ...rel } });
  const edges: OntologyEdge[] = (draft.relations || []).map((rel) => ({
    id: rel.id,
    source: rel.source,
    target: rel.target,
    type: "semantic",
    markerEnd: { type: MarkerType.ArrowClosed, color: "#4969a0" },
    style: { stroke: "#6887ba", strokeWidth: 1.7 },
    data: {
      title: rel.name,
      subtitle: cardinalities[rel.cardinality || "many_many"],
      onEdit: () => editRel(rel),
    },
  }));
  async function publish() {
    setBusy(true);
    setError("");
    try {
      const next = await api<Snapshot>("/ontology", "PUT", {
        base_version: saved.version,
        definition: draft,
      });
      setSaved(next);
      setDraft(next.definition);
      setNote("已发布 v" + next.version);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <header className="pagehead">
        <div>
          <h1>本体模型</h1>
          <p>
            v{saved.version} · {dirty ? "有未发布的草稿" : "已发布"}
          </p>
        </div>
        <div className="actions">
          <button onClick={() => setAssistant(true)}>
            <Sparkles size={16} />
            AI 构建助手
          </button>
          <button className="primary" disabled={!dirty || busy} onClick={publish}>
            发布本体
          </button>
        </div>
      </header>
      <ErrorLine text={error} />
      <div className="tabs" aria-label="建模工作区">
        {(["对象与关系", "生命周期", "业务事件", "业务规则"] as const).map((t) => (
          <button key={t} aria-pressed={tab === t} onClick={() => setTab(t)}>
            {t}
          </button>
        ))}
      </div>
      {tab === "对象与关系" ? (
        <>
          <div className="sectionhead">
            <div>
              <strong>模型画布</strong>{" "}
              <small>
                v{saved.version} · {dirty ? "有未发布的草稿" : "已发布"}
              </small>
            </div>
            <div className="actions">
              <button onClick={() => setEditor({ kind: "object", obj: newObj() })}>
                <Plus size={15} />
                对象类型
              </button>
              <button
                disabled={!draft.objects?.length}
                onClick={() => setEditor({ kind: "relation", rel: emptyRel(draft) })}
              >
                <GitBranch size={15} />
                关系
              </button>
            </div>
          </div>
          <div className="canvas">
            <ReactFlow
              nodes={nodes}
              edges={edges}
              nodeTypes={types}
              edgeTypes={semanticEdgeTypes}
              onNodesChange={onNodesChange}
              onNodeClick={(_, node) => editObject(node.data.obj)}
              onNodeDragStop={(_, n) => {
                const p = loadPositions();
                p[n.id] = n.position;
                localStorage.setItem(layoutKey, JSON.stringify(p));
              }}
              onConnect={(c) =>
                setEditor({
                  kind: "relation",
                  rel: emptyRel(draft, c.source, c.target),
                })
              }
              fitView
              fitViewOptions={{ maxZoom: 1, padding: 0.22 }}
              minZoom={0.25}
              deleteKeyCode={null}
              ariaLabelConfig={diagramAria}
            >
              <Background gap={20} size={1} />
              <FitModel count={nodes.length} />
              <CanvasTools />
            </ReactFlow>
          </div>
        </>
      ) : (
        <Behavior tab={tab} draft={draft} change={setDraft} />
      )}
      <div className="sectionhead">
        <small>
          {draft.objects?.length || 0} 个对象类型 · {edges.length} 条关系
        </small>
        {dirty && (
          <button
            onClick={() => {
              setDraft(saved.definition);
              setNote("");
            }}
          >
            放弃未发布修改
          </button>
        )}
      </div>
      <p role="status" className="notice">
        {note}
      </p>
      {editor && (
        <DefinitionForm
          key={editor.kind + (editor.original || "")}
          editor={editor}
          draft={draft}
          close={() => setEditor(null)}
          apply={(next) => {
            setDraft(next);
            setNote("");
            setEditor(null);
          }}
        />
      )}
      {assistant && (
        <Assistant
          read={read}
          draft={draft}
          version={saved.version}
          close={() => setAssistant(false)}
          apply={(next) => {
            setDraft(next);
            setAssistant(false);
            setNote("建议已加入草稿，发布后生效。");
          }}
        />
      )}
    </>
  );
}

function DefinitionForm({
  editor,
  draft,
  close,
  apply,
}: {
  editor: Editor;
  draft: Definition;
  close: () => void;
  apply: (d: Definition) => void;
}) {
  const [obj, setObj] = useState(editor.kind === "object" ? editor.obj : newObj());
  const [rel, setRel] = useState(editor.kind === "relation" ? editor.rel : emptyRel(draft));
  const [error, setError] = useState("");
  const isObject = editor.kind === "object",
    original = editor.original,
    objList = draft.objects || [],
    relations = draft.relations || [];
  function save(e: FormEvent) {
    e.preventDefault();
    const item = isObject ? obj : rel,
      list = isObject ? objList : relations;
    if (list.some((x) => x.id === item.id && x.id !== original)) {
      setError("该标识已存在。");
      return;
    }
    const slots = obj.properties || [];
    if (new Set(slots.map((p) => p.id)).size !== slots.length) {
      setError("属性标识必须唯一。");
      return;
    }
    apply(
      isObject
        ? {
            ...draft,
            objects: original ? objList.map((o) => (o.id === original ? obj : o)) : [...objList, obj],
          }
        : {
            ...draft,
            relations: original ? relations.map((r) => (r.id === original ? rel : r)) : [...relations, rel],
          },
    );
  }
  const item = isObject ? obj : rel;
  function field(key: "id" | "name", val: string) {
    if (isObject) setObj({ ...obj, [key]: val });
    else setRel({ ...rel, [key]: val });
  }
  return (
    <Dialog title={(original ? "编辑" : "新增") + (isObject ? "对象类型" : "关系")} close={close}>
      <form onSubmit={save} className="stack">
        <div className="pair">
          <label>
            名称
            <input
              required
              maxLength={120}
              value={item.name}
              onChange={(e) => field("name", e.target.value)}
            />
          </label>
          <label>
            英文标识
            <input
              required
              pattern="[A-Za-z][A-Za-z0-9_.\-]*"
              maxLength={80}
              disabled={!!original}
              value={item.id}
              onChange={(e) => field("id", e.target.value)}
            />
          </label>
        </div>
        {isObject ? (
          <>
            <label>
              如何识别同一对象
              <input
                required
                value={obj.identity || "名称"}
                onChange={(e) => setObj({ ...obj, identity: e.target.value })}
              />
            </label>
            <label>
              定义
              <textarea
                value={obj.definition || ""}
                onChange={(e) => setObj({ ...obj, definition: e.target.value })}
              />
            </label>
            <h3>属性</h3>
            {(obj.properties || []).map((p, i) => (
              <div className="prop-row" key={i}>
                {(["name", "id", "type"] as const).map((k) => {
                  const change = (v: string) =>
                    setObj({
                      ...obj,
                      properties: obj.properties!.map((x, n) => (n === i ? { ...x, [k]: v } : x)),
                    });
                  return k === "type" ? (
                    <label key={k}>
                      类型
                      <select value={p.type || "text"} onChange={(e) => change(e.target.value)}>
                        {Object.entries(typeNames).map(([v, n]) => (
                          <option value={v} key={v}>
                            {n}
                          </option>
                        ))}
                      </select>
                    </label>
                  ) : (
                    <label key={k}>
                      {k === "name" ? "属性名称" : "属性标识"}
                      <input
                        required
                        pattern={k === "id" ? "[A-Za-z][A-Za-z0-9_.\\-]*" : undefined}
                        value={p[k]}
                        onChange={(e) => change(e.target.value)}
                      />
                    </label>
                  );
                })}
                <button
                  type="button"
                  aria-label={"移除属性" + p.name}
                  onClick={() =>
                    setObj({
                      ...obj,
                      properties: obj.properties!.filter((_, n) => n !== i),
                    })
                  }
                >
                  移除
                </button>
              </div>
            ))}
            <button
              type="button"
              onClick={() =>
                setObj({
                  ...obj,
                  properties: [...(obj.properties || []), { id: "", name: "", type: "text" }],
                })
              }
            >
              添加属性
            </button>
          </>
        ) : (
          <>
            <div className="pair">
              {(["source", "target"] as const).map((k) => (
                <label key={k}>
                  {k === "source" ? "起点类型" : "终点类型"}
                  <select value={rel[k]} onChange={(e) => setRel({ ...rel, [k]: e.target.value })}>
                    {objList.map((o) => (
                      <option key={o.id} value={o.id}>
                        {o.name}
                      </option>
                    ))}
                  </select>
                </label>
              ))}
            </div>
            <label>
              关系基数
              <select
                value={rel.cardinality || "many_many"}
                onChange={(e) => setRel({ ...rel, cardinality: e.target.value })}
              >
                {Object.entries(cardinalities).map(([v, n]) => (
                  <option key={v} value={v}>
                    {n}
                  </option>
                ))}
              </select>
            </label>
          </>
        )}
        <ErrorLine text={error} />
        <div className="actions">
          {original && (
            <button
              type="button"
              onClick={() => {
                if (isObject && relations.some((r) => r.source === original || r.target === original)) {
                  setError("请先从草稿中移除关联此对象的关系。");
                  return;
                }
                apply(
                  isObject
                    ? {
                        ...draft,
                        objects: objList.filter((o) => o.id !== original),
                      }
                    : {
                        ...draft,
                        relations: relations.filter((r) => r.id !== original),
                      },
                );
              }}
            >
              从草稿移除
            </button>
          )}
          <button className="primary">保存到草稿</button>
        </div>
      </form>
    </Dialog>
  );
}

type DraftProposal = {
  definition: Definition;
  instruction?: string;
  first_validation_issue?: string;
  groundings?: {
    unit_id: string; kind: "property" | "relation"; object_type: string;
    subject: string; field: string; value: string | number | boolean; quote: string;
  }[];
};
function Assistant({
  read,
  draft,
  version,
  close,
  apply,
}: {
  read: OpenSource;
  draft: Definition;
  version: number;
  close: () => void;
  apply: (d: Definition) => void;
}) {
  const reference = new URLSearchParams(location.hash.split("?")[1]).get("document") || "";
  const [text, setText] = useState(
      reference ? "请从参考资料识别需要管理的对象、属性和有向关系，并给出可发布的建模建议。" : "",
    ),
    [doc, setDoc] = useState(reference),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const [proposal, setProposal] = useState<Definition>();
  const [ground, setGround] = useState(!!reference);
  const [examples, setExamples] = useState<NonNullable<DraftProposal["groundings"]>>([]);
  const [firstIssue, setFirstIssue] = useState("");
  const docs = useResource<Doc[]>("/documents");
  useEffect(() => {
    setProposal(undefined);
    setFirstIssue("");
    if (!doc) return;
    const controller = new AbortController();
    api<DraftProposal | null>(
      "/ontology/suggestions/lookup",
      "POST",
      { document_id: doc, base_version: version, definition: draft },
      controller.signal,
    )
      .then((saved) => {
        if (saved && !controller.signal.aborted) {
          setProposal(saved.definition);
          setText(saved.instruction || "");
          setExamples(saved.groundings || []);
          setFirstIssue(saved.first_validation_issue || "");
        }
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError((e as Error).message);
      });
    return () => controller.abort();
  }, [doc, version, draft]);
  const changes: string[] = [];
  for (const obj of proposal?.objects || []) {
    const before = draft.objects?.find((o) => o.id === obj.id);
    if (!before) changes.push("新增对象 " + obj.name);
    for (const p of obj.properties || [])
      if (!before?.properties?.some((x) => x.id === p.id))
        changes.push(obj.name + " · " + p.name + "（" + typeNames[p.type || "text"] + "）");
  }
  for (const r of proposal?.relations || [])
    if (!draft.relations?.some((x) => x.id === r.id))
      changes.push("新增关系 " + r.source + " → " + r.name + " → " + r.target);
  for (const o of proposal?.objects || []) {
    const before = draft.objects?.find((x) => x.id === o.id);
    if (o.event_spec && JSON.stringify(o.event_spec) !== JSON.stringify(before?.event_spec))
      changes.push("业务事件 " + o.name + " · 主体 " + o.event_spec.subject_type_id);
    if (o.lifecycle && JSON.stringify(o.lifecycle) !== JSON.stringify(before?.lifecycle)) {
      changes.push(
        o.name + " · 状态 " + o.lifecycle.states.map((id) => o.lifecycle?.state_names?.[id] || id).join("、"),
      );
      for (const t of o.lifecycle.transitions || [])
        changes.push(
          t.name +
            " · " +
            t.from_state +
            " → " +
            t.to_state +
            (t.rule_ids?.length ? " · 规则 " + t.rule_ids.join("、") : "") +
            (t.required_event_type_ids?.length ? " · 所需事件 " + t.required_event_type_ids.join("、") : ""),
        );
    }
  }
  for (const r of proposal?.rules || [])
    if (!draft.rules?.some((v) => v.id === r.id))
      changes.push("业务规则 " + r.name + " · " + (r.conditions?.length || 0) + " 项判断条件");
  return (
    <Dialog title="AI 构建助手" close={close}>
      <form
        className="stack"
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          setError("");
          setProposal(undefined);
          setFirstIssue("");
          try {
            const v = await api<DraftProposal>("/ontology/assist", "POST", {
              base_version: version,
              definition: draft,
              instruction: text,
              document_id: doc || null,
              ground_in_document: ground && !!doc,
            });
            setProposal(v.definition);
            setExamples(v.groundings || []);
            setFirstIssue(v.first_validation_issue || "");
          } catch (e) {
            setError((e as Error).message);
          } finally {
            setBusy(false);
          }
        }}
      >
        <label>
          想构建哪些对象、关系或业务行为？
          <textarea
            required
            placeholder="例如，项目从执行中到已交付，需要交付日期和一次验收事件。"
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
        </label>
        <label>
          参考资料
          <select disabled={busy} value={doc} onChange={(e) => setDoc(e.target.value)}>
            <option value="">仅使用以上说明</option>
            {(docs.data || [])
              .filter((d) => d.active)
              .map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name}
                </option>
              ))}
          </select>
        </label>
        {doc && (
          <label className="check">
            <input type="checkbox" checked={ground} onChange={(e) => setGround(e.target.checked)} />
            用可逐字核对的原文样例验证新增定义
          </label>
        )}
        <button disabled={busy} className="primary">
          {busy ? "正在生成…" : "生成建模建议"}
        </button>
        <ErrorLine text={error || docs.error} />
      </form>
      {proposal && (
        <section>
          <h3>建议加入草稿的变更</h3>
          {firstIssue && (
            <p role="status">首次建议未通过校验（{firstIssue}）。以下为重新生成并通过校验的草稿。</p>
          )}
          <ul>
            {changes.map((c, i) => (
              <li key={i}>{c}</li>
            ))}
          </ul>
          {examples.length > 0 && (
            <details>
              <summary>已核对的原文样例（{examples.length}）</summary>
              {examples.map((g, i) => {
                const obj = proposal.objects?.find((o) => o.id === g.object_type);
                const fields = g.kind === "property" ? obj?.properties : proposal.relations;
                const label = fields?.find((p) => p.id === g.field)?.name || g.field;
                return (
                  <div className="inset" key={g.unit_id + i}>
                    <strong>{g.subject}</strong> · {label} · {typeof g.value === "boolean" ? (g.value ? "是" : "否") : g.value}
                    <blockquote>{g.quote}</blockquote>
                    <button type="button" onClick={async () => {
                      try {
                        const source = await api<Source>("/sources/" + g.unit_id);
                        read({revision: source.revision_id, unit: source.id});
                      } catch (e) {
                        setError((e as Error).message);
                      }
                    }}>查看样例原文</button>
                  </div>
                );
              })}
            </details>
          )}
          <details className="model-preview">
            <summary>查看完整定义与判断条件</summary>
            <pre>{JSON.stringify(proposal, null, 2)}</pre>
          </details>
          <button className="primary" onClick={() => apply(proposal)}>
            采纳到草稿
          </button>
        </section>
      )}
    </Dialog>
  );
}
