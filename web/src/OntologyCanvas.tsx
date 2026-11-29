import { useEffect } from "react";
import "@xyflow/react/dist/style.css";
import "./ontology-canvas.css";
import {
  BaseEdge,
  EdgeLabelRenderer,
  getBezierPath,
  useReactFlow,
  useViewport,
  useNodes,
  useEdges,
  Position,
  type Edge,
  type EdgeProps,
} from "@xyflow/react";
export type OntologyEdge = Edge<
  {
    title: string;
    subtitle: string;
    onEdit?: () => void;
    dim?: boolean;
    lane?: number;
  },
  "semantic"
>;
export type LabelObstacle = { x: number; y: number; width: number; height: number };
// Move only the label, never a user's saved node. Fixed two-line labels keep
// geometry stable; the full title and definition remain available on hover/click.
export function clearLabelPosition(
  x: number,
  y: number,
  nodes: LabelObstacle[],
  width = 140,
  height = 48,
) {
  const halfWidth = width / 2 + 8,
    halfHeight = height / 2 + 8;
  const candidates = [
    { x, y },
    ...nodes.flatMap((n) => [
      { x: n.x - halfWidth, y },
      { x: n.x + n.width + halfWidth, y },
      { x, y: n.y - halfHeight },
      { x, y: n.y + n.height + halfHeight },
    ]),
  ];
  const clear = candidates.filter((p) =>
    nodes.every(
      (n) =>
        p.x + halfWidth <= n.x ||
        p.x - halfWidth >= n.x + n.width ||
        p.y + halfHeight <= n.y ||
        p.y - halfHeight >= n.y + n.height,
    ),
  );
  return (
    clear.sort((a, b) => Math.hypot(a.x - x, a.y - y) - Math.hypot(b.x - x, b.y - y))[0] || { x, y }
  );
}
// Attach the connector to the two facing borders. Reversing an edge must
// reverse the arrow, including when the user drags one node past the other.
function connector(
  a: LabelObstacle,
  b: LabelObstacle,
  self: boolean,
  offset: number,
): [string, number, number] {
  const ax = a.x + a.width / 2,
    ay = a.y + a.height / 2;
  const bx = b.x + b.width / 2,
    by = b.y + b.height / 2;
  if (self) {
    const right = a.x + a.width,
      reach = 75 + offset;
    return [
      `M ${right},${ay - 18} C ${right + reach},${ay - 55} ${right + reach},${ay + 55} ${right},${ay + 18}`,
      right + reach * 0.75,
      ay,
    ];
  }
  const horizontal = Math.abs(bx - ax) > Math.abs(by - ay);
  const dir = Math.sign(horizontal ? bx - ax : by - ay) || 1;
  const [from, to] = horizontal ? [Position.Right, Position.Left] : [Position.Bottom, Position.Top];
  const [path, x, y] = getBezierPath({
    sourceX: ax + (horizontal ? (dir * a.width) / 2 : offset),
    sourceY: ay + (horizontal ? offset : (dir * a.height) / 2),
    targetX: bx + (horizontal ? (-dir * b.width) / 2 : offset),
    targetY: by + (horizontal ? offset : (-dir * b.height) / 2),
    sourcePosition: dir > 0 ? from : to,
    targetPosition: dir > 0 ? to : from,
  });
  return [path, x, y];
}

export function SemanticEdge(props: EdgeProps<OntologyEdge>) {
  const nodes = useNodes(),
    edges = useEdges<OntologyEdge>();
  const { getInternalNode } = useReactFlow();
  const rects = new Map(
    nodes.map((n) => {
      const measured = getInternalNode(n.id)?.measured || n.measured;
      return [n.id, { ...n.position, width: measured?.width || 204, height: measured?.height || 100 }];
    }),
  );
  const obstacles: LabelObstacle[] = [...rects.values()];
  let [path, x, y] = getBezierPath(props),
    label = { x, y };
  for (const edge of edges) {
    const a = rects.get(edge.source),
      b = rects.get(edge.target);
    if (!a || !b) continue;
    const siblings = edges.filter(
      (e) =>
        (e.source === edge.source && e.target === edge.target) ||
        (e.source === edge.target && e.target === edge.source),
    );
    const offset = (siblings.findIndex((e) => e.id === edge.id) - (siblings.length - 1) / 2) * 14;
    const [line, cx, cy] = connector(a, b, edge.source === edge.target, offset);
    const placed = clearLabelPosition(cx, cy, obstacles);
    if (edge.id === props.id) {
      path = line;
      x = cx;
      y = cy;
      label = placed;
    }
    obstacles.push({ x: placed.x - 70, y: placed.y - 24, width: 140, height: 48 });
  }
  return (
    <>
      <BaseEdge path={path} markerEnd={props.markerEnd} style={props.style} interactionWidth={20} />
      {(label.x !== x || label.y !== y) && (
        <path
          d={`M ${x},${y} L ${label.x},${label.y}`}
          stroke="#adc4e4"
          strokeDasharray="3 3"
          fill="none"
          pointerEvents="none"
          opacity={props.data?.dim ? 0.16 : 1}
        />
      )}
      <EdgeLabelRenderer>
        <button
          type="button"
          className={`ontology-edge-label nodrag nopan${props.data?.dim ? " is-dim" : ""}`}
          style={{
            transform: `translate(-50%, -50%) translate(${label.x}px,${label.y}px)`,
          }}
          disabled={!props.data?.onEdit}
          aria-label={`${props.data?.onEdit ? "编辑" : "转换："}${props.data?.title}`}
          title={`${props.data?.title} · ${props.data?.subtitle}`}
          onClick={(e) => {
            e.stopPropagation();
            props.data?.onEdit?.();
          }}
        >
          <b>{props.data?.title}</b>
          <small>{props.data?.subtitle}</small>
        </button>
      </EdgeLabelRenderer>
    </>
  );
}
export const semanticEdgeTypes = { semantic: SemanticEdge };
export const diagramAria = {
  "controls.zoomIn": "放大",
  "controls.zoomOut": "缩小",
  "controls.fitView": "适应全图",
  "controls.interactive": "切换画布交互",
  "node.a11yDescription.default": "点击查看定义，可用方向键选择。",
  "edge.a11yDescription.default": "点击查看关联定义。",
};
export function CanvasTools({
  focusId,
  initialReadable = false,
  followFocus = true,
  onFit,
}: {
  focusId?: string;
  initialReadable?: boolean;
  followFocus?: boolean;
  onFit?: () => void;
}) {
  const flow = useReactFlow();
  const { zoom } = useViewport();
  function focus(id?: string) {
    const node = id ? flow.getNode(id) : flow.getNodes()[0];
    if (node)
      void flow.setCenter(
        node.position.x + (node.measured?.width || 220) / 2,
        node.position.y + (node.measured?.height || 190) / 2,
        { zoom: 0.9, duration: 150 },
      );
  }
  useEffect(() => {
    if (initialReadable) {
      const first = flow.getNodes()[0];
      if (first)
        void flow.setViewport({
          x: 24 - first.position.x * 0.9,
          y: 24 - first.position.y * 0.9,
          zoom: 0.9,
        });
    }
  }, []);
  useEffect(() => {
    if (focusId && followFocus) focus(focusId);
  }, [focusId, followFocus]);
  return (
    <div className="ontology-canvas-tools nodrag nopan" aria-label="画布缩放">
      <button type="button" aria-label="缩小画布" title="缩小" onClick={() => void flow.zoomOut()}>
        −
      </button>
      <span aria-label="当前缩放比">{Math.round(zoom * 100)}%</span>
      <button type="button" aria-label="放大画布" title="放大" onClick={() => void flow.zoomIn()}>
        ＋
      </button>
      <button
        type="button"
        onClick={onFit ?? (() => void flow.fitView({ padding: 0.15, maxZoom: 1, duration: 150 }))}
        title="显示全部定义；密集图请再聚焦阅读"
      >
        适应全图
      </button>
      <button type="button" onClick={() => focus(focusId)}>
        聚焦阅读
      </button>
    </div>
  );
}
