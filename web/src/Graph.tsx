import { useState } from "react";
import { Background, MarkerType, Position, ReactFlow } from "@xyflow/react";
import { FileText, Network } from "lucide-react";
import { useResource, type Ref } from "./api";
import { CanvasTools, diagramAria } from "./OntologyCanvas";
import { ErrorLine } from "./ui";

type Entity = { id: string; name: string; type_name: string };
type Edge = {
  id: string;
  name: string;
  field: string;
  source_id: string;
  target_id: string;
  unit_id: string;
  revision_id: string;
};
type Path = { nodes: Entity[]; edges: Edge[] };
type Detail = {
  entity: Entity;
  paths: Path[];
  limit_per_depth: number;
  facts: {
    id: string;
    field_name: string;
    value: string | number | boolean;
    revision_id: string;
    unit_id: string;
  }[];
};
export function Graph({ read }: { read: (r: Ref) => void }) {
  const [q, setQ] = useState(""),
    [chosen, setChosen] = useState(""),
    [hops, setHops] = useState(2),
    [direction, setDirection] = useState("both");
  const list = useResource<Entity[]>("/graph/entities?q=" + encodeURIComponent(q));
  const id = list.data?.some((n) => n.id === chosen) ? chosen : list.data?.[0]?.id;
  const result = useResource<Detail>(
    id ? "/graph/entities/" + id + "?hops=" + hops + "&direction=" + direction : null,
  );
  const detail = result.data,
    nodes = new Map<string, { entity: Entity; depth: number }>(),
    edges = new Map<string, Edge>();
  if (detail) {
    nodes.set(detail.entity.id, { entity: detail.entity, depth: 0 });
    for (const path of detail.paths) {
      path.nodes.forEach((entity, depth) => {
        if (!nodes.has(entity.id)) nodes.set(entity.id, { entity, depth });
      });
      path.edges.forEach((e) => edges.set(e.id, e));
    }
  }
  const rows = new Map<number, number>();
  const diagram = [...nodes.values()].map(({ entity, depth }) => {
    const row = rows.get(depth) || 0;
    rows.set(depth, row + 1);
    return {
      id: entity.id,
      position: { x: depth * 270, y: row * 108 },
      sourcePosition: Position.Right,
      targetPosition: Position.Left,
      data: {
        label: (
          <>
            <small>{entity.type_name}</small>
            <strong>{entity.name}</strong>
          </>
        ),
      },
      className: entity.id === id ? "graph-focus" : "",
    };
  });
  const openEdge = (e: Edge) => read({ revision: e.revision_id, unit: e.unit_id });
  return (
    <>
      <header className="pagehead">
        <div>
          <h1>知识图谱</h1>
          <p>选择实体，沿已采用的关系查看路径与原文。</p>
        </div>
      </header>
      <div className="graph-filters">
        <label>
          查找实体
          <input type="search" value={q} placeholder="输入名称" onChange={(e) => setQ(e.target.value)} />
        </label>
        <label>
          起点实体
          <select value={id || ""} onChange={(e) => setChosen(e.target.value)}>
            <option value="" disabled>
              选择实体
            </option>
            {list.data?.map((n) => (
              <option key={n.id} value={n.id}>
                {n.name} · {n.type_name}
              </option>
            ))}
          </select>
        </label>
        <label>
          遍历方向
          <select value={direction} onChange={(e) => setDirection(e.target.value)}>
            <option value="both">双向查看</option>
            <option value="out">沿出边</option>
            <option value="in">沿入边</option>
          </select>
        </label>
        <label>
          查询深度
          <select value={hops} onChange={(e) => setHops(Number(e.target.value))}>
            {[1, 2, 3, 4].map((n) => (
              <option key={n} value={n}>
                {n} 跳以内
              </option>
            ))}
          </select>
        </label>
      </div>
      <ErrorLine text={list.error || result.error} />
      {detail ? (
        <>
          <div className="behavior-canvas graph-canvas">
            <ReactFlow
              key={[id, hops, direction].join("-")}
              fitView
              fitViewOptions={{ maxZoom: 1, padding: 0.22 }}
              minZoom={0.1}
              nodes={diagram}
              nodesDraggable={false}
              nodesConnectable={false}
              deleteKeyCode={null}
              ariaLabelConfig={diagramAria}
              edges={[...edges.values()].map((e) => ({
                id: e.id,
                source: e.source_id,
                target: e.target_id,
                label: e.name,
                markerEnd: { type: MarkerType.ArrowClosed },
              }))}
              onEdgeClick={(_, link) => {
                const e = edges.get(link.id);
                if (e) openEdge(e);
              }}
            >
              <Background gap={20} />
              <CanvasTools />
            </ReactFlow>
          </div>
          <section className="graph-reading">
            <h2>{detail.entity.name}的属性</h2>
            {detail.facts.length ? (
              detail.facts.map((f) => (
                <button key={f.id} onClick={() => read({ revision: f.revision_id, unit: f.unit_id })}>
                  <span>
                    {f.field_name} · {String(f.value)}
                  </span>
                  <FileText size={15} />
                </button>
              ))
            ) : (
              <small>暂无已采用的属性。</small>
            )}
            <h2>关系路径</h2>
            {detail.paths.map((path) => (
              <div className="graph-path" key={path.edges.map((e) => e.id).join("/")}>
                <span>{path.nodes[0].name}</span>
                {path.edges.map((e, i) => (
                  <span key={e.id}>
                    <button onClick={() => openEdge(e)} aria-label={"查看" + e.name + "的原文"}>
                      {e.source_id === path.nodes[i].id ? e.name + " →" : "← " + e.name}
                      <FileText size={12} />
                    </button>
                    {path.nodes[i + 1].name}
                  </span>
                ))}
              </div>
            ))}
            {detail.paths.length === 0 && <small>该方向和深度内暂无已采用的关系。</small>}
            {detail.paths.length > 0 && (
              <small>每个深度最多显示 {detail.limit_per_depth} 条路径。点击关系可核对该跳的出处。</small>
            )}
          </section>
        </>
      ) : (
        list.data?.length === 0 && (
          <div className="empty">
            <Network size={30} />
            <h3>{q ? "没有匹配的实体" : "还没有已采用的事实"}</h3>
            {!q && (
              <p>
                在<a href="#/facts">事实账本</a>
                采用一条属性或关系后，对应实体会出现在这里。
              </p>
            )}
          </div>
        )
      )}
    </>
  );
}
