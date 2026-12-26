// Conversion between the stored workflow graph (ARCHITECTURE §6) and React Flow's canvas state.
// Only shapes and display rules live here; the backend validator decides whether a graph is valid.
import { MarkerType, type Edge, type Node } from "@xyflow/react";

import type {
  Graph,
  GraphEdge,
  GraphIssue,
  GraphNode,
  NodeType,
  Operator,
  RuleGroup,
  TaskField,
} from "../../api/types";

/** How far a run got at a node, for the read-only execution map; `skipped` means it never ran. */
export type ExecutionState = "success" | "failed" | "waiting" | "running" | "skipped";

export type FlowNodeData = {
  node: GraphNode;
  issues: GraphIssue[];
  /** Display-only state the canvas adds; never saved. */
  view?: NodeView;
  /** Set only on a run's execution map. */
  execution?: ExecutionState;
};

export interface NodeView {
  /** Output handles that already lead somewhere. */
  connected: string[];
  /** True when the backend has checked the current draft and found nothing wrong with this node. */
  ready: boolean;
  onAddStep: (nodeId: string, handle: string, anchor: DOMRect) => void;
}
export type FlowNode = Node<FlowNodeData>;
export type FlowEdge = Edge;

// --- Node catalogue ------------------------------------------------------------------------

interface NodeMeta {
  title: string;
  description: string;
  /** Outgoing edge labels, mirroring the engine's HANDLES. */
  handles: readonly string[];
  accent: string;
  iconTone: string;
}

export const NODE_META: Record<NodeType, NodeMeta> = {
  trigger: {
    title: "Trigger",
    description: "Starts the workflow when another system sends a request to its URL",
    handles: ["next"],
    accent: "border-t-sky-500",
    iconTone: "bg-sky-50 text-sky-600 ring-sky-200",
  },
  condition: {
    title: "Condition",
    description: "Chooses a path by checking the incoming data against rules",
    handles: ["true", "false"],
    accent: "border-t-amber-500",
    iconTone: "bg-amber-50 text-amber-600 ring-amber-200",
  },
  webhook: {
    title: "Webhook",
    description: "Sends data to another system's API, retrying if it fails",
    handles: ["success", "failure"],
    accent: "border-t-violet-500",
    iconTone: "bg-violet-50 text-violet-600 ring-violet-200",
  },
  task: {
    title: "Human task",
    description: "Asks a person to fill in a form, then continues with their decision",
    handles: ["complete", "reject"],
    accent: "border-t-emerald-500",
    iconTone: "bg-emerald-50 text-emerald-600 ring-emerald-200",
  },
};

export const PALETTE_TYPES: NodeType[] = ["condition", "webhook", "task"];

export const OPERATORS: { value: Operator; label: string }[] = [
  { value: "==", label: "equals" },
  { value: "!=", label: "does not equal" },
  { value: ">", label: "greater than" },
  { value: ">=", label: "at least" },
  { value: "<", label: "less than" },
  { value: "<=", label: "at most" },
  { value: "contains", label: "contains" },
  { value: "starts_with", label: "starts with" },
  { value: "is_empty", label: "is empty" },
];

export const HTTP_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE"] as const;

const NEGATIVE_HANDLES = new Set(["false", "failure", "reject"]);

/** Plain-language names for the engine's branch handles; the stored handle names never change. */
export const BRANCH_LABELS: Record<string, string> = {
  next: "Next",
  true: "If true",
  false: "If false",
  success: "On success",
  failure: "On failure",
  complete: "If completed",
  reject: "If rejected",
};

export const branchLabel = (handle: string | null | undefined) => BRANCH_LABELS[handle ?? ""] ?? handle ?? "";
export const isNegativeBranch = (handle: string | null | undefined) => NEGATIVE_HANDLES.has(handle ?? "");

// --- Graph <-> canvas ----------------------------------------------------------------------

/** Reads a stored draft. Drafts may be incomplete, so missing parts become empty lists. */
export function draftToFlow(draft: Record<string, unknown>): { nodes: FlowNode[]; edges: FlowEdge[] } {
  const graph = draft as Partial<Graph>;
  const nodes = (Array.isArray(graph.nodes) ? (graph.nodes as GraphNode[]) : []).map((node) =>
    toFlowNode(node),
  );
  const edges = (Array.isArray(graph.edges) ? graph.edges : []).map(toFlowEdge);
  return { nodes, edges };
}

export function toFlowNode(node: GraphNode): FlowNode {
  return {
    id: node.id,
    type: "workflow",
    position: { x: node.position?.x ?? 0, y: node.position?.y ?? 0 },
    data: { node, issues: [] },
    deletable: node.type !== "trigger",
  };
}

export function toFlowEdge(edge: GraphEdge): FlowEdge {
  return { id: edge.id, source: edge.source, target: edge.target, sourceHandle: edge.handle };
}

/** The graph to save: canvas positions plus each node's stored config, edges by handle. */
export function flowToGraph(nodes: FlowNode[], edges: FlowEdge[]): Graph {
  return {
    nodes: nodes.map(({ id, position, data }) => ({
      ...data.node,
      id,
      position: { x: Math.round(position.x), y: Math.round(position.y) },
    })),
    edges: edges.map((edge) => ({
      id: edge.id,
      source: edge.source,
      target: edge.target,
      handle: edge.sourceHandle ?? "",
    })),
  };
}

/** Display props derived from the handle, so stored edges stay minimal. Colours follow the theme. */
export function decorateEdge(edge: FlowEdge): FlowEdge {
  const negative = isNegativeBranch(edge.sourceHandle);
  const color = edge.selected ? "var(--accent)" : negative ? "var(--edge-negative)" : "var(--edge)";
  return {
    ...edge,
    type: "smoothstep",
    label: branchLabel(edge.sourceHandle),
    labelStyle: { fill: negative ? "var(--edge-negative)" : "var(--fg-2)", fontWeight: 600, fontSize: 11 },
    labelBgStyle: { fill: "var(--surface)", stroke: "var(--line)" },
    labelBgPadding: [6, 3],
    labelBgBorderRadius: 4,
    style: { stroke: color, strokeWidth: edge.selected ? 2.5 : 1.75 },
    markerEnd: { type: MarkerType.ArrowClosed, color, width: 16, height: 16 },
  };
}

// --- Layout --------------------------------------------------------------------------------

export const NODE_WIDTH = 240;
const NODE_HEIGHT = 150;
const COLUMN_GAP = 340;
const ROW_GAP = 190;

function overlaps(a: { x: number; y: number }, b: { x: number; y: number }) {
  return Math.abs(a.x - b.x) < NODE_WIDTH + 40 && Math.abs(a.y - b.y) < NODE_HEIGHT + 30;
}

/** The nearest free spot at or below the wanted one, so a new node never covers another. */
export function freePosition(nodes: FlowNode[], wanted: { x: number; y: number }) {
  const spot = { x: Math.round(wanted.x), y: Math.round(wanted.y) };
  while (nodes.some((n) => overlaps(n.position, spot))) spot.y += ROW_GAP;
  return spot;
}

/** Where the next step after one of a node's outputs goes: one column right, fanned out by branch. */
export function successorPosition(nodes: FlowNode[], source: FlowNode, handle: string) {
  const handles = NODE_META[source.data.node.type].handles;
  const offset = handles.indexOf(handle) - (handles.length - 1) / 2;
  return freePosition(nodes, { x: source.position.x + COLUMN_GAP, y: source.position.y + offset * ROW_GAP });
}

// --- New nodes ---------------------------------------------------------------------------

export function nextNodeId(type: NodeType, existing: Iterable<string>): string {
  const taken = new Set(existing);
  let n = 1;
  while (taken.has(`${type}_${n}`)) n += 1;
  return `${type}_${n}`;
}

export function newEdgeId(existing: Iterable<string>): string {
  const taken = new Set(existing);
  let n = 1;
  while (taken.has(`e${n}`)) n += 1;
  return `e${n}`;
}

/** A starting config per node type. Empty required values are reported by validation. */
export function newNode(type: NodeType, id: string, position: { x: number; y: number }): GraphNode {
  const label = NODE_META[type].title;
  switch (type) {
    case "trigger":
      return { id, type, label, position, config: {} };
    case "condition":
      return {
        id,
        type,
        label,
        position,
        config: { logic: "AND", rules: [{ left: "", op: "==", right: "" }] },
      };
    case "webhook":
      return {
        id,
        type,
        label,
        position,
        config: {
          method: "POST",
          url: "",
          headers: { "Content-Type": "application/json" },
          body: {},
          max_attempts: 3,
          backoff_seconds: 2,
          timeout_seconds: 10,
        },
      };
    case "task":
      return {
        id,
        type,
        label,
        position,
        config: { task_type_id: "", title: "", assignee: { mode: "static", user_id: "" }, instructions: "", context: [] },
      };
  }
}

// --- Display helpers ---------------------------------------------------------------------

/** `{{trigger.payload.amount}}` reads as `amount`; other text is shown as written. */
export function prettyTemplate(value: unknown): string {
  const text = typeof value === "string" ? value : JSON.stringify(value ?? "");
  const match = /^\{\{\s*([\w.]+)\s*\}\}$/.exec(text.trim());
  if (!match?.[1]) return text;
  const path = match[1];
  return path.startsWith("trigger.payload.") ? path.slice("trigger.payload.".length) : path.replace(/^nodes\./, "");
}

export function describeRules(group: RuleGroup): string {
  const first = group.rules[0];
  if (!first) return "No rules yet";
  const op = OPERATORS.find((o) => o.value === ("op" in first ? first.op : ""))?.label ?? "";
  const text =
    "logic" in first
      ? `(${describeRules(first)})`
      : `${prettyTemplate(first.left) || "…"} ${op} ${first.op === "is_empty" ? "" : prettyTemplate(first.right)}`;
  const more = group.rules.length - 1;
  return `If ${text.trim()}${more > 0 ? ` ${group.logic === "AND" ? "and" : "or"} ${more} more` : ""}`;
}

export interface Variable {
  path: string;
  /** Which step it comes from, for grouping in the picker. */
  source: string;
  label: string;
}

const PAYLOAD_REF = /trigger\.payload\.([A-Za-z_][\w.]*)/g;

/** Payload fields the workflow already refers to; the payload itself has no fixed schema. */
export function knownPayloadFields(nodes: GraphNode[]): string[] {
  const found = new Set<string>();
  for (const node of nodes) {
    for (const match of JSON.stringify(node.config).matchAll(PAYLOAD_REF)) {
      if (match[1]) found.add(match[1].replace(/\.$/, ""));
    }
  }
  return [...found].filter(Boolean).sort();
}

/** Nodes that always run before this one, so their outputs are safe to read. */
export function upstreamNodes(nodeId: string, nodes: FlowNode[], edges: FlowEdge[]): GraphNode[] {
  const seen = new Set<string>();
  const queue = [nodeId];
  while (queue.length) {
    const current = queue.shift();
    for (const edge of edges) {
      if (edge.target === current && !seen.has(edge.source)) {
        seen.add(edge.source);
        queue.push(edge.source);
      }
    }
  }
  return nodes.filter((n) => seen.has(n.id)).map((n) => n.data.node);
}

/** Variables a node can use: the trigger payload, then outputs of the steps before it. */
export function variablesFor(
  nodeId: string,
  nodes: FlowNode[],
  edges: FlowEdge[],
  taskFields: (taskTypeId: string) => TaskField[],
): Variable[] {
  const payload = knownPayloadFields(nodes.map((n) => n.data.node)).map((field) => ({
    path: `trigger.payload.${field}`,
    source: "Request data",
    label: field,
  }));
  const outputs = upstreamNodes(nodeId, nodes, edges)
    .filter((node) => node.type !== "trigger")
    .flatMap((node) => {
      const fields = node.type === "task" ? taskFields(node.config.task_type_id) : [];
      return outputPaths(node, fields).map((path) => ({
        path,
        source: node.label || NODE_META[node.type].title,
        label: path.slice(`nodes.${node.id}.output.`.length),
      }));
    });
  return [...payload, ...outputs];
}

const FIELD_NAMES: Record<string, string> = {
  label: "Name",
  "config.url": "URL",
  "config.method": "Method",
  "config.headers": "Headers",
  "config.body": "Body",
  "config.max_attempts": "Attempts",
  "config.backoff_seconds": "Delay between attempts",
  "config.timeout_seconds": "Timeout",
  "config.task_type_id": "Task form",
  "config.title": "Task title",
  "config.assignee": "Assignee",
  "config.assignee.user_id": "Assignee",
  "config.assignee.template": "Assignee",
  "config.rules": "Rules",
  "config.instructions": "Instructions",
};

/** The part of an issue's path inside its node (`config.url`), used to focus the matching field. */
export function issueFieldKey(issue: GraphIssue): string | null {
  const match = /^nodes\.\d+\.(.+)$/.exec(issue.field ?? "");
  // Pydantic names the union member it tried (`static`, `Rule`); the form has no such level.
  return match?.[1]?.replace(/\.(static|dynamic|Rule|RuleGroup)(?=\.|$)/g, "") ?? null;
}

/**
 * An issue in plain words, without the engine's node prefix and type names. The server names
 * steps by id, which stays stable for tools; `stepName` swaps each known id for its label.
 */
export function friendlyIssue(issue: GraphIssue, stepName?: (nodeId: string) => string | undefined): string {
  const key = issueFieldKey(issue);
  let text = issue.message.replace(/^\w+ "[^"]*": /, "").replace(/^[\w.]+: /, "");
  text = text
    .replace(/^String should have at least 1 character$/, "is required")
    .replace(/^Field required$/, "is required")
    .replace(/^Input should be a valid UUID.*$/, "is required");
  if (stepName) {
    text = text
      .replace(/"([^"]+)"/g, (quoted, id: string) => {
        const name = stepName(id);
        return name ? `“${name}”` : quoted;
      })
      .replace(/cycle: (.+)$/, (_, ids: string) => `cycle: ${ids.split(" -> ").map((id) => stepName(id) ?? id).join(" → ")}`);
  }
  const rule = key ? /^config\.rules\.(\d+)/.exec(key) : null;
  if (rule && /^a rule /.test(text)) return `Rule ${Number(rule[1]) + 1} ${text.slice("a rule ".length)}`;
  const detail = key ? /^config\.context\.(\d+)/.exec(key) : null;
  const name = key
    ? (FIELD_NAMES[key] ??
      (rule ? `Rule ${Number(rule[1]) + 1}` : detail ? `Request detail ${Number(detail[1]) + 1}` : null))
    : null;
  return name ? `${name} ${text}` : text.charAt(0).toUpperCase() + text.slice(1);
}

/** Template paths a node can read from an upstream node's output. */
export function outputPaths(node: GraphNode, taskFields: TaskField[] = []): string[] {
  const base = `nodes.${node.id}.output`;
  switch (node.type) {
    case "trigger":
      return ["trigger.payload.<field>"];
    case "condition":
      return [`${base}.result`];
    case "webhook":
      return [`${base}.status_code`, `${base}.body`, `${base}.attempts`];
    case "task":
      return [
        `${base}.decision`,
        `${base}.completed_by`,
        ...(taskFields.length ? taskFields.map((f) => `${base}.fields.${f.name}`) : [`${base}.fields.<name>`]),
      ];
  }
}
