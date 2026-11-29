import { useState } from "react";
import { Background, MarkerType, Position, ReactFlow } from "@xyflow/react";
import { ArrowRight, Plus } from "lucide-react";
import type { Definition, ObjectType, Transition } from "./api";
import { BehaviorForm, stateName, type BehaviorEdit } from "./BehaviorForms";
import { CanvasTools, diagramAria } from "./OntologyCanvas";

export type BehaviorTab = "生命周期" | "业务事件" | "业务规则";
export function Behavior({
  tab,
  draft,
  change,
}: {
  tab: BehaviorTab;
  draft: Definition;
  change: (d: Definition) => void;
}) {
  const objects = draft.objects || [],
    subjects = objects.filter((o) => o.category !== "event");
  const [selected, setSelected] = useState(""),
    [edit, setEdit] = useState<BehaviorEdit>();
  const choices = tab === "业务规则" ? objects : subjects;
  const obj = choices.find((o) => o.id === selected) || choices[0],
    life = obj?.lifecycle;
  const events = objects.filter((o) => o.category === "event" && o.event_spec?.subject_type_id === obj?.id);
  const rules = (draft.rules || []).filter((r) => r.object_type_id === obj?.id);
  const transitions = life?.transitions || [];
  const selectTransition = (item: Transition) => setEdit({ kind: "transition", obj, item });
  function eventPlacement(e: ObjectType) {
    const spec = e.event_spec;
    if (life && spec?.state_id) return "状态 · " + stateName(life, spec.state_id);
    if (spec?.transition_id)
      return "转换 · " + (transitions.find((t) => t.id === spec.transition_id)?.name || spec.transition_id);
    return "通用事件";
  }
  return (
    <section className="behavior">
      <div className="sectionhead">
        <label className="inline-field">
          {tab === "业务规则" ? "适用对象" : "主体对象"}
          <select value={obj?.id || ""} onChange={(e) => setSelected(e.target.value)}>
            {choices.map((o) => (
              <option key={o.id} value={o.id}>
                {o.name}
              </option>
            ))}
          </select>
        </label>
        {obj && (
          <div className="actions">
            {tab === "生命周期" && (
              <>
                <button onClick={() => setEdit({ kind: "life", obj })}>
                  {life ? "管理状态" : "创建生命周期"}
                </button>
                {life && (
                  <button onClick={() => setEdit({ kind: "transition", obj })}>
                    <Plus size={15} />
                    新增转换
                  </button>
                )}
              </>
            )}
            {tab === "业务事件" && (
              <button onClick={() => setEdit({ kind: "event", owner: obj.id })}>
                <Plus size={15} />
                新增业务事件
              </button>
            )}
            {tab === "业务规则" && (
              <button onClick={() => setEdit({ kind: "rule", owner: obj.id })}>
                <Plus size={15} />
                新增业务规则
              </button>
            )}
          </div>
        )}
      </div>
      {!obj ? (
        <p className="empty">请先在「对象与关系」创建对象类型。</p>
      ) : (
        <>
          {tab === "生命周期" &&
            (life ? (
              <>
                <div className="behavior-canvas">
                  <ReactFlow
                    key={obj.id + life.states.join("-")}
                    fitView
                    fitViewOptions={{ maxZoom: 1, padding: 0.22 }}
                    nodesDraggable={false}
                    deleteKeyCode={null}
                    ariaLabelConfig={diagramAria}
                    nodes={life.states.map((id, i) => ({
                      id,
                      position: {
                        x: (i % 3) * 270,
                        y: Math.floor(i / 3) * 145,
                      },
                      sourcePosition: Position.Right,
                      targetPosition: Position.Left,
                      data: {
                        label: (
                          <>
                            <small>
                              {id === life.initial_state
                                ? "初始状态"
                                : transitions.some((t) => t.from_state === id)
                                  ? "状态"
                                  : "终态"}
                            </small>
                            <strong>{stateName(life, id)}</strong>
                            {events
                              .filter((e) => e.event_spec?.state_id === id)
                              .map((e) => (
                                <small className="state-event" key={e.id}>
                                  事件 · {e.name}
                                </small>
                              ))}
                          </>
                        ),
                      },
                    }))}
                    edges={transitions.map((t) => ({
                      id: t.id,
                      source: t.from_state,
                      target: t.to_state,
                      label: [
                        t.name,
                        ...events.filter((e) => e.event_spec?.transition_id === t.id).map((e) => e.name),
                      ].join(" · "),
                      markerEnd: { type: MarkerType.ArrowClosed },
                      style: { stroke: "#557caa", strokeWidth: 2 },
                    }))}
                    onConnect={(c) =>
                      setEdit({
                        kind: "transition",
                        obj,
                        from: c.source,
                        to: c.target,
                      })
                    }
                    onNodeClick={() => setEdit({ kind: "life", obj })}
                    onEdgeClick={(_, e) => {
                      const tr = transitions.find((t) => t.id === e.id);
                      if (tr) selectTransition(tr);
                    }}
                  >
                    <Background gap={22} />
                    <CanvasTools />
                  </ReactFlow>
                </div>
                <div className="behavior-list">
                  {transitions.map((t) => (
                    <button key={t.id} onClick={() => selectTransition(t)}>
                      <span>
                        <strong>{t.name}</strong>
                        <small>
                          {stateName(life, t.from_state)} → {stateName(life, t.to_state)}
                        </small>
                      </span>
                      <span>
                        {(t.rule_ids || [])
                          .map((id) => rules.find((r) => r.id === id)?.name)
                          .filter(Boolean)
                          .join("、")}
                        {(t.required_event_type_ids || []).map((id) => (
                          <small key={id}>需要事件 · {objects.find((o) => o.id === id)?.name}</small>
                        ))}
                      </span>
                      <ArrowRight size={15} />
                    </button>
                  ))}
                </div>
              </>
            ) : (
              <p className="empty">为{obj.name}添加初始状态，再连接状态定义转换。</p>
            ))}
          {tab === "业务事件" && (
            <div className="behavior-list">
              {events.length ? (
                events.map((e) => (
                  <button key={e.id} onClick={() => setEdit({ kind: "event", obj: e, owner: obj.id })}>
                    <span>
                      <strong>{e.name}</strong>
                      <small>{eventPlacement(e)}</small>
                    </span>
                    <span>{(e.properties || []).map((p) => p.name).join("、")}</span>
                    <ArrowRight size={15} />
                  </button>
                ))
              ) : (
                <p className="empty">{obj.name}还没有业务事件。可将事件关联到状态或转换。</p>
              )}
            </div>
          )}
          {tab === "业务规则" && (
            <div className="behavior-list">
              {rules.length ? (
                rules.map((r) => (
                  <button key={r.id} onClick={() => setEdit({ kind: "rule", item: r, owner: obj.id })}>
                    <span>
                      <strong>{r.name}</strong>
                      <small>
                        {r.mode === "manual" ? "人工判断" : "自动判断"} · {(r.conditions || []).length}{" "}
                        项条件 · {r.match === "any" ? "满足任一" : "满足全部"}
                      </small>
                    </span>
                    <span>
                      {transitions
                        .filter((t) => t.rule_ids?.includes(r.id))
                        .map((t) => t.name)
                        .join("、")}
                    </span>
                    <ArrowRight size={15} />
                  </button>
                ))
              ) : (
                <p className="empty">为{obj.name}定义自动判断条件或人工核对说明。</p>
              )}
            </div>
          )}
        </>
      )}
      {edit && (
        <BehaviorForm
          edit={edit}
          draft={draft}
          close={() => setEdit(undefined)}
          apply={(d) => {
            change(d);
            setEdit(undefined);
          }}
        />
      )}
    </section>
  );
}
