import "@xyflow/react/dist/style.css";

import { Background, BackgroundVariant, Controls, MarkerType, ReactFlow, type Edge } from "@xyflow/react";

import type { Graph, RunStep } from "../../api/types";
import { useTheme } from "../../lib/theme";
import { decorateEdge, draftToFlow, type ExecutionState, type FlowEdge, type FlowNode } from "../builder/graph";
import { WorkflowNode } from "../builder/WorkflowNode";

const NODE_TYPES = { workflow: WorkflowNode };

const STATE: Record<RunStep["status"], ExecutionState> = {
  success: "success",
  failed: "failed",
  waiting: "waiting",
  running: "running",
};

const TAKEN: Record<ExecutionState, string> = {
  success: "#10b981",
  failed: "#ef4444",
  waiting: "#f59e0b",
  running: "#0ea5e9",
  skipped: "var(--edge)",
};

/**
 * A read-only workflow canvas. With `steps` it is a run drawn on the graph of the exact version
 * it was pinned to; without, it is a plain preview (AI Architect proposals). Steps run one after another,
 * so an edge was taken when its source and target are consecutive steps; it takes the colour of
 * the step it led to. Read-only: nothing here can change the workflow.
 */
export function ExecutionMap({
  graph,
  steps,
  selected,
  onSelect,
  label = "Execution path",
  controls = "bottom-left",
}: {
  graph: Graph;
  steps?: RunStep[];
  selected: string | null;
  onSelect: (nodeId: string | null) => void;
  label?: string;
  controls?: "bottom-left" | "top-left";
}) {
  const { dark } = useTheme();
  const flow = draftToFlow(graph as unknown as Record<string, unknown>);
  const latest = new Map((steps ?? []).map((step) => [step.node_id, step]));
  const taken = new Set(
    (steps ?? []).slice(1).map((step, i) => `${steps?.[i]?.node_id}->${step.node_id}`),
  );

  const nodes: FlowNode[] = flow.nodes.map((node) => {
    const step = latest.get(node.id);
    return {
      ...node,
      selected: node.id === selected,
      draggable: false,
      connectable: false,
      deletable: false,
      data: steps ? { ...node.data, execution: step ? STATE[step.status] : "skipped" } : node.data,
    };
  });
  const edges: Edge[] = flow.edges.map((edge: FlowEdge) => {
    const base = decorateEdge(edge);
    if (!steps) return { ...base, focusable: false };
    const target = latest.get(edge.target);
    if (!taken.has(`${edge.source}->${edge.target}`) || !target) {
      return { ...base, style: { ...base.style, opacity: 0.45, strokeDasharray: "4 4" }, focusable: false };
    }
    const color = TAKEN[STATE[target.status]];
    return {
      ...base,
      animated: target.status === "running",
      focusable: false,
      style: { stroke: color, strokeWidth: 2.75 },
      markerEnd: { type: MarkerType.ArrowClosed, color, width: 16, height: 16 },
    };
  });

  return (
    <ReactFlow<FlowNode, Edge>
      nodes={nodes}
      edges={edges}
      nodeTypes={NODE_TYPES}
      colorMode={dark ? "dark" : "light"}
      nodesDraggable={false}
      nodesConnectable={false}
      elementsSelectable
      deleteKeyCode={null}
      onNodeClick={(_, node) => onSelect(node.id === selected ? null : node.id)}
      onPaneClick={() => onSelect(null)}
      fitView
      fitViewOptions={{ padding: 0.12, maxZoom: 1 }}
      minZoom={0.3}
      aria-label={label}
    >
      <Background variant={BackgroundVariant.Dots} gap={20} size={1.4} color="var(--dots)" />
      <Controls showInteractive={false} position={controls} />
    </ReactFlow>
  );
}
