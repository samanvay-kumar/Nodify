import "@xyflow/react/dist/style.css";

import {
  Background,
  BackgroundVariant,
  Controls,
  MiniMap,
  ReactFlow,
  ReactFlowProvider,
  reconnectEdge,
  useEdgesState,
  useNodesState,
  useReactFlow,
  type Connection,
  type EdgeChange,
  type NodeChange,
} from "@xyflow/react";
import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type DragEvent,
  type KeyboardEvent,
} from "react";
import { Link, useBlocker, useParams, useSearchParams } from "react-router";

import { API_BASE_URL } from "../../api/client";
import type { GraphIssue, GraphNode, NodeType, WorkflowDetail } from "../../api/types";
import { AlertIcon, ChevronLeftIcon, HistoryIcon, InfoIcon, PlayIcon, PlusIcon } from "../../components/icons";
import {
  Alert,
  Badge,
  Button,
  ButtonLink,
  ConfirmDialog,
  ErrorState,
  LoadingState,
  Modal,
  Spinner,
} from "../../components/ui";
import { useTheme } from "../../lib/theme";
import { hasUnsavedChanges, setUnsavedChanges } from "../../lib/unsaved";
import { classNames, errorMessage, formatDateTime } from "../../lib/utils";
import { useUsers } from "../admin/api";
import { useTaskTypes } from "../tasks/api";
import {
  usePublishWorkflow,
  useRenameWorkflow,
  useRollback,
  useSaveDraft,
  useValidateWorkflow,
  useVersions,
  useWorkflow,
} from "../workflows/api";
import { RunWorkflowDialog } from "../workflows/RunWorkflowDialog";
import { EdgePanel, NodePanel, WorkflowOverview } from "./ConfigPanel";
import {
  branchLabel,
  decorateEdge,
  draftToFlow,
  flowToGraph,
  freePosition,
  issueFieldKey,
  newEdgeId,
  newNode,
  nextNodeId,
  NODE_META,
  PALETTE_TYPES,
  successorPosition,
  toFlowNode,
  variablesFor,
  type FlowEdge,
  type FlowNode,
} from "./graph";
import { NODE_ICONS, WorkflowNode } from "./WorkflowNode";

const NODE_TYPES = { workflow: WorkflowNode };
const DRAG_TYPE = "application/x-workflow-node";
const NO_ISSUES: GraphIssue[] = [];
const MINIMAP_COLORS: Record<NodeType, string> = {
  trigger: "#0ea5e9",
  condition: "#f59e0b",
  webhook: "#8b5cf6",
  task: "#10b981",
};

export function BuilderPage() {
  const { workflowId = "" } = useParams();
  const workflow = useWorkflow(workflowId);
  if (workflow.isPending) return <LoadingState label="Loading workflow…" />;
  if (workflow.isError) return <ErrorState error={workflow.error} onRetry={() => void workflow.refetch()} />;
  return (
    <ReactFlowProvider>
      <Builder key={workflow.data.id} workflow={workflow.data} />
    </ReactFlowProvider>
  );
}

type Notice = { tone: "green" | "red" | "amber"; text: string } | null;
/** The step chooser: after a specific output, or a free-standing step from the toolbar button. */
type Chooser = { left: number; top: number; source?: { nodeId: string; handle: string } } | null;

function Builder({ workflow }: { workflow: WorkflowDetail }) {
  const [initial] = useState(() => draftToFlow(workflow.draft_graph));
  const [nodes, setNodes, onNodesChange] = useNodesState<FlowNode>(initial.nodes);
  const [edges, setEdges, onEdgesChange] = useEdgesState<FlowEdge>(initial.edges);
  const [dirty, setDirty] = useState(false);
  const [issues, setIssues] = useState<GraphIssue[]>([]);
  /** The issues describe the draft as saved; any later edit makes the "configured" marks stale. */
  const [checked, setChecked] = useState(false);
  const [notice, setNotice] = useState<Notice>(null);
  const [params] = useSearchParams();
  // Run history links here with ?versions to open the version list directly.
  const [versionsOpen, setVersionsOpen] = useState(() => params.has("versions"));
  const [runOpen, setRunOpen] = useState(false);
  const [overviewOpen, setOverviewOpen] = useState(false);
  const [chooser, setChooser] = useState<Chooser>(null);
  const [focus, setFocus] = useState<{ field: string | null; token: number }>({ field: null, token: 0 });
  const canvas = useRef<HTMLDivElement>(null);
  const { screenToFlowPosition, deleteElements, setCenter, getZoom } = useReactFlow<FlowNode, FlowEdge>();
  const { dark } = useTheme();
  const taskTypes = useTaskTypes();

  const save = useSaveDraft(workflow.id);
  const validate = useValidateWorkflow(workflow.id);
  const publish = usePublishWorkflow(workflow.id);
  const busy = save.isPending || validate.isPending || publish.isPending;
  const webhookUrl = `${API_BASE_URL}${workflow.hook_path}`;

  // The saved draft is checked once on open, so incomplete steps are marked from the start.
  const checkedOnOpen = useRef(false);
  const { mutateAsync: runValidation } = validate;
  useEffect(() => {
    if (checkedOnOpen.current) return;
    checkedOnOpen.current = true;
    runValidation()
      .then((result) => {
        setIssues(result.issues);
        setChecked(true);
      })
      .catch(() => undefined);
  }, [runValidation]);

  // --- Unsaved changes -------------------------------------------------------------------

  // A confirmed sign-out clears the shared flag first, so it is not asked about twice.
  const blocker = useBlocker(
    ({ currentLocation, nextLocation }) =>
      dirty && hasUnsavedChanges() && currentLocation.pathname !== nextLocation.pathname,
  );
  useEffect(() => {
    setUnsavedChanges(dirty);
    return () => setUnsavedChanges(false);
  }, [dirty]);
  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  useEffect(() => {
    if (notice?.tone !== "green") return;
    const timer = setTimeout(() => setNotice(null), 4000);
    return () => clearTimeout(timer);
  }, [notice]);

  const markDirty = useCallback(() => {
    setDirty(true);
    setChecked(false);
  }, []);

  // --- Canvas edits ----------------------------------------------------------------------

  const handleNodesChange = useCallback(
    (changes: NodeChange<FlowNode>[]) => {
      onNodesChange(changes);
      if (changes.some((c) => c.type === "remove" || c.type === "add" || (c.type === "position" && c.position))) {
        markDirty();
      }
    },
    [onNodesChange, markDirty],
  );

  const handleEdgesChange = useCallback(
    (changes: EdgeChange<FlowEdge>[]) => {
      onEdgesChange(changes);
      if (changes.some((c) => c.type === "remove" || c.type === "add")) markDirty();
    },
    [onEdgesChange, markDirty],
  );

  const onConnect = useCallback(
    (connection: Connection) => {
      const { source, target, sourceHandle } = connection;
      if (!sourceHandle || source === target) return;
      // Each branch handle leads to one next step: a new connection replaces the old one.
      setEdges((current) => [
        ...current.filter((e) => !(e.source === source && e.sourceHandle === sourceHandle)),
        { id: newEdgeId(current.map((e) => e.id)), source, target, sourceHandle },
      ]);
      markDirty();
    },
    [setEdges, markDirty],
  );

  const onReconnect = useCallback(
    (oldEdge: FlowEdge, connection: Connection) => {
      if (!connection.sourceHandle || connection.source === connection.target) return;
      setEdges((current) => reconnectEdge(oldEdge, connection, current, { shouldReplaceId: false }));
      markDirty();
    },
    [setEdges, markDirty],
  );

  /** Adds a step, optionally wired to an output, then selects it so its settings open. */
  const addNode = (type: NodeType, position: { x: number; y: number }, from?: { nodeId: string; handle: string }) => {
    const id = nextNodeId(type, nodes.map((n) => n.id));
    setNodes((current) => [
      ...current.map((n) => ({ ...n, selected: false })),
      { ...toFlowNode(newNode(type, id, position)), selected: true },
    ]);
    setEdges((current) => [
      ...current.map((e) => ({ ...e, selected: false })),
      ...(from
        ? [{ id: newEdgeId(current.map((e) => e.id)), source: from.nodeId, target: id, sourceHandle: from.handle }]
        : []),
    ]);
    markDirty();
    setChooser(null);
    // Centre once the settings panel has opened and narrowed the canvas, so the new step stays in view.
    setTimeout(() => void setCenter(position.x + 160, position.y + 75, { zoom: getZoom(), duration: 300 }), 50);
  };

  const chooseStep = (type: NodeType) => {
    const from = chooser?.source;
    const source = from && nodes.find((n) => n.id === from.nodeId);
    if (from && source) {
      addNode(type, successorPosition(nodes, source, from.handle), from);
      return;
    }
    const box = canvas.current?.getBoundingClientRect();
    const centre = box
      ? screenToFlowPosition({ x: box.left + box.width / 2 - 120, y: box.top + box.height / 2 - 75 })
      : { x: 0, y: 0 };
    addNode(type, freePosition(nodes, centre));
  };

  const openChooser = useCallback((anchor: DOMRect, source?: { nodeId: string; handle: string }) => {
    const box = canvas.current?.getBoundingClientRect();
    if (!box) return;
    setChooser({
      left: Math.min(anchor.right - box.left + 8, box.width - 300),
      top: Math.max(8, Math.min(anchor.top - box.top, box.height - 260)),
      source,
    });
  }, []);

  const onAddStep = useCallback(
    (nodeId: string, handle: string, anchor: DOMRect) => openChooser(anchor, { nodeId, handle }),
    [openChooser],
  );

  const onDrop = (event: DragEvent) => {
    event.preventDefault();
    const type = event.dataTransfer.getData(DRAG_TYPE) as NodeType;
    if (!PALETTE_TYPES.includes(type)) return;
    addNode(type, freePosition(nodes, screenToFlowPosition({ x: event.clientX - 120, y: event.clientY - 40 })));
  };

  const updateNode = (node: GraphNode) => {
    setNodes((current) => current.map((n) => (n.id === node.id ? { ...n, data: { ...n.data, node } } : n)));
    markDirty();
  };

  const clearSelection = () => {
    setNodes((current) => current.map((n) => (n.selected ? { ...n, selected: false } : n)));
    setEdges((current) => current.map((e) => (e.selected ? { ...e, selected: false } : e)));
  };

  /** Jumps to the step an issue belongs to and focuses the field it is about. */
  const selectIssue = (issue: GraphIssue) => {
    const node = nodes.find((n) => n.id === issue.node_id);
    if (!node) {
      setOverviewOpen(true);
      return;
    }
    setNodes((current) => current.map((n) => ({ ...n, selected: n.id === node.id })));
    setEdges((current) => current.map((e) => ({ ...e, selected: false })));
    setFocus({ field: issueFieldKey(issue), token: Date.now() });
    void setCenter(node.position.x + 120, node.position.y + 75, { zoom: Math.max(getZoom(), 0.8), duration: 300 });
  };

  // --- Save, validate, publish -----------------------------------------------------------

  const saveDraft = async (): Promise<boolean> => {
    try {
      const saved = await save.mutateAsync(flowToGraph(nodes, edges));
      setIssues(saved.issues);
      setDirty(false);
      setChecked(true);
      return true;
    } catch (error) {
      setNotice({ tone: "red", text: `Could not save the draft: ${errorMessage(error)}` });
      return false;
    }
  };

  const onSave = async () => {
    if (await saveDraft()) setNotice({ tone: "green", text: "Draft saved." });
  };

  const checkDraft = async (): Promise<boolean> => {
    if (dirty && !(await saveDraft())) return false;
    try {
      const result = await validate.mutateAsync();
      setIssues(result.issues);
      setChecked(true);
      return result.valid;
    } catch (error) {
      setNotice({ tone: "red", text: errorMessage(error) });
      return false;
    }
  };

  const onValidate = async () => {
    const valid = await checkDraft();
    if (valid) setNotice({ tone: "green", text: "Everything checks out. The draft is ready to publish." });
    else if (!save.isError) setOverviewOpen(true);
  };

  const onPublish = async () => {
    if (!(await checkDraft())) {
      setOverviewOpen(true);
      setNotice({ tone: "amber", text: "Fix the problems listed in the panel before publishing." });
      return;
    }
    try {
      const version = await publish.mutateAsync();
      setNotice({ tone: "green", text: `Published version ${version.version_no}. New runs use it from now on.` });
    } catch (error) {
      setNotice({ tone: "red", text: `Publish failed: ${errorMessage(error)}` });
    }
  };

  // --- Derived view state ----------------------------------------------------------------

  const issuesByNode = useMemo(() => {
    const map = new Map<string, GraphIssue[]>();
    for (const issue of issues) {
      if (issue.node_id) map.set(issue.node_id, [...(map.get(issue.node_id) ?? []), issue]);
    }
    return map;
  }, [issues]);

  const displayNodes = useMemo(
    () =>
      nodes.map((n) => ({
        ...n,
        data: {
          ...n.data,
          issues: issuesByNode.get(n.id) ?? NO_ISSUES,
          view: {
            connected: edges.filter((e) => e.source === n.id).map((e) => e.sourceHandle ?? ""),
            ready: checked && !issuesByNode.has(n.id),
            onAddStep,
          },
        },
      })),
    [nodes, edges, issuesByNode, checked, onAddStep],
  );
  const displayEdges = useMemo(() => edges.map(decorateEdge), [edges]);
  const selectedNode = nodes.find((n) => n.selected);
  const selectedEdge = selectedNode ? undefined : edges.find((e) => e.selected);
  const nodeLabel = (id: string) => {
    const node = nodes.find((n) => n.id === id)?.data.node;
    return node ? node.label || NODE_META[node.type].title : id;
  };
  const panelOpen = Boolean(selectedNode || selectedEdge || overviewOpen);
  const trigger = nodes.find((n) => n.data.node.type === "trigger");
  const triggerConnected = trigger && edges.some((e) => e.source === trigger.id);

  let guidance: { text: string; action?: { label: string; run: () => void } } | null = null;
  if (trigger && !triggerConnected) {
    guidance = { text: "Start here: choose “Add step” next to the trigger to decide what happens when a request arrives." };
  } else if (issues.length > 0) {
    guidance = {
      text: `${issues.length} problem${issues.length === 1 ? "" : "s"} to fix before this workflow can be published.`,
      action: { label: "Show problems", run: () => setOverviewOpen(true) },
    };
  } else if (checked && !workflow.live_version_no && workflow.status === "active") {
    guidance = { text: "Everything checks out. Publish to make the start URL live." };
  }

  return (
    <div className="relative flex h-full flex-col">
      <Toolbar
        workflow={workflow}
        dirty={dirty}
        busy={busy}
        saving={save.isPending}
        validating={validate.isPending && !publish.isPending}
        publishing={publish.isPending}
        issueCount={issues.length}
        onSave={() => void onSave()}
        onValidate={() => void onValidate()}
        onPublish={() => void onPublish()}
        onVersions={() => setVersionsOpen(true)}
        onRun={() => setRunOpen(true)}
        onDetails={() => {
          clearSelection();
          setOverviewOpen(true);
        }}
      />
      {workflow.status === "archived" && (
        <div className="border-b border-amber-200 bg-amber-50 px-5 py-2 text-xs text-amber-900">
          This workflow is archived: its start URL refuses new requests.
        </div>
      )}

      <div className="flex min-h-0 flex-1">
        <div
          ref={canvas}
          className="relative min-w-0 flex-1 bg-canvas"
          onDragOver={(e) => e.preventDefault()}
          onDrop={onDrop}
        >
          <ReactFlow<FlowNode, FlowEdge>
            nodes={displayNodes}
            edges={displayEdges}
            nodeTypes={NODE_TYPES}
            colorMode={dark ? "dark" : "light"}
            onNodesChange={handleNodesChange}
            onEdgesChange={handleEdgesChange}
            onConnect={onConnect}
            onReconnect={onReconnect}
            onPaneClick={() => setChooser(null)}
            onNodeClick={() => setChooser(null)}
            deleteKeyCode={["Backspace", "Delete"]}
            fitView
            fitViewOptions={{ padding: 0.2, minZoom: 0.75, maxZoom: 1 }}
            minZoom={0.3}
          >
            <Background variant={BackgroundVariant.Dots} gap={20} size={1.4} color="var(--dots)" />
            <Controls showInteractive={false} position="bottom-left" fitViewOptions={{ padding: 0.15, minZoom: 0.55, maxZoom: 1 }} />
            <MiniMap
              pannable
              zoomable
              className="!rounded-md !border !border-line"
              style={{ width: 168, height: 112 }}
              nodeColor={(n) => MINIMAP_COLORS[(n as FlowNode).data.node.type]}
            />
          </ReactFlow>

          <div className="pointer-events-none absolute inset-x-0 top-3 z-20 flex items-start gap-3 px-3">
            <Button
              variant="ghost"
              className="glass pointer-events-auto text-fg"
              icon={<PlusIcon className="size-4" />}
              aria-haspopup="menu"
              aria-expanded={chooser !== null && !chooser.source}
              onClick={(e) => (chooser ? setChooser(null) : openChooser(e.currentTarget.getBoundingClientRect()))}
            >
              Add step
            </Button>
            {guidance && (
              <div className="pointer-events-auto mx-auto flex max-w-xl items-center gap-3 glass rounded-lg px-3.5 py-2 text-sm text-fg-2 [&>svg]:text-accent-fg">
                <InfoIcon className="size-4 shrink-0" />
                <span>{guidance.text}</span>
                {guidance.action && (
                  <button type="button" onClick={guidance.action.run} className="shrink-0 font-semibold underline-offset-2 hover:underline">
                    {guidance.action.label}
                  </button>
                )}
              </div>
            )}
          </div>

          {chooser && (
            <StepChooser
              left={chooser.source ? chooser.left : 12}
              top={chooser.source ? chooser.top : 56}
              title={chooser.source ? `After ${nodeLabel(chooser.source.nodeId)} · ${branchLabel(chooser.source.handle)}` : "Add a step"}
              draggable={!chooser.source}
              onChoose={chooseStep}
              onClose={() => setChooser(null)}
            />
          )}

          {notice && (
            <div className="absolute bottom-6 left-1/2 z-30 w-full max-w-lg -translate-x-1/2 px-4">
              <div className="shadow-lg">
                <Alert tone={notice.tone}>
                  <div className="flex items-start justify-between gap-3">
                    <span>{notice.text}</span>
                    <button type="button" className="opacity-60 hover:opacity-100" onClick={() => setNotice(null)} aria-label="Dismiss">
                      ✕
                    </button>
                  </div>
                </Alert>
              </div>
            </div>
          )}
        </div>

        {panelOpen && (
          <aside className="w-[22rem] shrink-0 overflow-y-auto overflow-x-hidden xl:w-[26rem] border-l border-line bg-surface pb-6" aria-label="Step settings">
            {selectedNode ? (
              <NodePanel
                key={selectedNode.id}
                node={selectedNode.data.node}
                issues={issuesByNode.get(selectedNode.id) ?? NO_ISSUES}
                variables={variablesFor(
                  selectedNode.id,
                  nodes,
                  edges,
                  (id) => taskTypes.data?.find((t) => t.id === id)?.fields ?? [],
                )}
                workflow={workflow}
                webhookUrl={webhookUrl}
                focus={focus}
                onChange={updateNode}
                onDelete={() => void deleteElements({ nodes: [{ id: selectedNode.id }] })}
                onClose={clearSelection}
              />
            ) : selectedEdge ? (
              <EdgePanel
                edge={selectedEdge}
                nodeLabel={nodeLabel}
                onDelete={() => void deleteElements({ edges: [{ id: selectedEdge.id }] })}
                onClose={clearSelection}
              />
            ) : (
              <WorkflowOverview
                workflow={workflow}
                webhookUrl={webhookUrl}
                issues={issues}
                nodeLabel={nodeLabel}
                onSelectIssue={selectIssue}
                onClose={() => setOverviewOpen(false)}
              />
            )}
          </aside>
        )}
      </div>

      {versionsOpen && <VersionsDialog workflow={workflow} onClose={() => setVersionsOpen(false)} />}
      {runOpen && <RunWorkflowDialog workflowId={workflow.id} unsavedChanges={dirty} onClose={() => setRunOpen(false)} />}
      <ConfirmDialog
        open={blocker.state === "blocked"}
        title="Leave without saving?"
        message="The draft has unsaved changes. They will be lost if you leave this page."
        confirmLabel="Discard changes"
        danger
        onConfirm={() => blocker.proceed?.()}
        onClose={() => blocker.reset?.()}
      />
    </div>
  );
}

// --- Step chooser --------------------------------------------------------------------------

function StepChooser({
  left,
  top,
  title,
  draggable,
  onChoose,
  onClose,
}: {
  left: number;
  top: number;
  title: string;
  draggable: boolean;
  onChoose: (type: NodeType) => void;
  onClose: () => void;
}) {
  const first = useRef<HTMLButtonElement>(null);
  useEffect(() => first.current?.focus(), []);
  return (
    <div
      role="menu"
      aria-label={title}
      style={{ left, top }}
      onKeyDown={(e) => e.key === "Escape" && onClose()}
      className="absolute z-30 w-72 rounded-lg border border-line bg-surface p-1.5 shadow-xl"
    >
      <p className="truncate px-2 pt-1 pb-1.5 text-xs font-medium text-fg-3">{title}</p>
      {PALETTE_TYPES.map((type, index) => {
        const meta = NODE_META[type];
        const Icon = NODE_ICONS[type];
        return (
          <button
            key={type}
            ref={index === 0 ? first : undefined}
            type="button"
            role="menuitem"
            draggable={draggable}
            onDragStart={(event) => {
              event.dataTransfer.setData(DRAG_TYPE, type);
              event.dataTransfer.effectAllowed = "move";
            }}
            onClick={() => onChoose(type)}
            className="flex w-full items-start gap-2.5 rounded-md p-2 text-left hover:bg-muted focus-visible:bg-muted"
          >
            <span className={classNames("flex size-8 shrink-0 items-center justify-center rounded-md ring-1 ring-inset", meta.iconTone)}>
              <Icon className="size-4" />
            </span>
            <span className="min-w-0">
              <span className="block text-sm font-medium text-fg">{meta.title}</span>
              <span className="block text-xs leading-snug text-fg-3">{meta.description}</span>
            </span>
          </button>
        );
      })}
      {draggable && <p className="px-2 pt-1 pb-1 text-[11px] text-fg-4">Click to add, or drag onto the canvas.</p>}
    </div>
  );
}

// --- Toolbar -----------------------------------------------------------------------------

function Toolbar({
  workflow,
  dirty,
  busy,
  saving,
  validating,
  publishing,
  issueCount,
  onSave,
  onValidate,
  onPublish,
  onVersions,
  onRun,
  onDetails,
}: {
  workflow: WorkflowDetail;
  dirty: boolean;
  busy: boolean;
  saving: boolean;
  validating: boolean;
  publishing: boolean;
  issueCount: number;
  onSave: () => void;
  onValidate: () => void;
  onPublish: () => void;
  onVersions: () => void;
  onRun: () => void;
  onDetails: () => void;
}) {
  const rename = useRenameWorkflow();
  const canRun = workflow.status === "active" && workflow.live_version_no != null;
  const runBlocked = workflow.status === "archived" ? "Archived workflows cannot run" : "Publish a version before running";
  const [name, setName] = useState(workflow.name);
  const [editing, setEditing] = useState(false);
  const [draftName, setDraftName] = useState(workflow.name);

  const commit = () => {
    const next = draftName.trim();
    setEditing(false);
    if (!next || next === name) return;
    rename.mutate({ id: workflow.id, name: next }, { onSuccess: (w) => setName(w.name) });
  };
  const onKey = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "Enter") commit();
    if (event.key === "Escape") setEditing(false);
  };

  return (
    <div className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-2 border-b border-line bg-surface px-4 py-2.5">
      <Link to="/workflows" className="rounded-md p-1.5 text-fg-3 hover:bg-muted hover:text-fg" aria-label="Back to workflows">
        <ChevronLeftIcon className="size-4.5" />
      </Link>
      <div className="flex min-w-0 items-center gap-2.5">
        {editing ? (
          <input
            autoFocus
            aria-label="Workflow name"
            className="rounded-md border border-accent bg-surface px-2 py-1 text-sm font-semibold text-fg focus:ring-2 focus:ring-accent/20 focus:outline-none"
            value={draftName}
            maxLength={200}
            onChange={(e) => setDraftName(e.target.value)}
            onBlur={commit}
            onKeyDown={onKey}
          />
        ) : (
          <button
            type="button"
            title="Rename"
            onClick={() => {
              setDraftName(name);
              setEditing(true);
            }}
            className="truncate rounded-md px-2 py-1 text-sm font-semibold text-fg hover:bg-muted"
          >
            {name}
          </button>
        )}
        {rename.isPending && <Spinner className="size-3.5 text-fg-4" />}
        {workflow.status === "archived" ? (
          <Badge>Archived</Badge>
        ) : workflow.live_version_no ? (
          <Badge tone="green">Live · v{workflow.live_version_no}</Badge>
        ) : (
          <Badge tone="amber">Not published</Badge>
        )}
        <span
          role="status"
          className={classNames("flex items-center gap-1.5 text-xs", dirty ? "text-amber-700" : "text-fg-3")}
        >
          <span className={classNames("size-1.5 rounded-full", dirty ? "bg-amber-500" : "bg-emerald-500")} />
          {dirty ? "Unsaved changes" : "Draft saved"}
        </span>
      </div>
      <div className="ml-auto flex flex-wrap items-center gap-1.5">
        {issueCount > 0 && (
          <Button size="sm" variant="ghost" className="text-red-700 hover:bg-red-50" icon={<AlertIcon className="size-3.5" />} onClick={onDetails}>
            {issueCount} problem{issueCount === 1 ? "" : "s"}
          </Button>
        )}
        <Button size="sm" variant="ghost" icon={<InfoIcon className="size-3.5" />} onClick={onDetails}>
          Details
        </Button>
        <ButtonLink to={`/workflows/${workflow.id}/runs`} size="sm" variant="ghost" icon={<HistoryIcon className="size-3.5" />}>
          Run history
        </ButtonLink>
        <Button size="sm" variant="ghost" onClick={onVersions}>
          Versions
        </Button>
        <span className="mx-1 h-5 w-px bg-line" />
        <Button
          size="sm"
          icon={<PlayIcon className="size-3.5 text-accent" />}
          onClick={onRun}
          disabled={!canRun}
          title={canRun ? `Run published version v${workflow.live_version_no}` : runBlocked}
        >
          Run workflow
        </Button>
        <span className="mx-1 h-5 w-px bg-line" />
        <Button size="sm" variant="ghost" onClick={onValidate} loading={validating} disabled={busy && !validating}>
          Validate
        </Button>
        <Button size="sm" onClick={onSave} loading={saving} disabled={busy && !saving}>
          Save draft
        </Button>
        <Button size="sm" variant="primary" onClick={onPublish} loading={publishing} disabled={busy && !publishing}>
          Publish
        </Button>
      </div>
    </div>
  );
}

// --- Versions ----------------------------------------------------------------------------

function VersionsDialog({ workflow, onClose }: { workflow: WorkflowDetail; onClose: () => void }) {
  const versions = useVersions(workflow.id);
  const users = useUsers();
  const rollback = useRollback(workflow.id);
  const [confirming, setConfirming] = useState<string | null>(null);

  return (
    <Modal open wide title="Published versions" onClose={onClose}>
      <p className="text-sm text-fg-3">
        Rolling back changes which version new runs use. Runs already started stay on their own version, and the draft
        on the canvas is not changed.
      </p>
      {versions.isPending ? (
        <LoadingState />
      ) : versions.isError ? (
        <ErrorState error={versions.error} />
      ) : versions.data.length === 0 ? (
        <p className="py-6 text-center text-sm text-fg-3">Nothing published yet.</p>
      ) : (
        <ul className="divide-y divide-line rounded-md border border-line">
          {versions.data.map((version) => (
            <li key={version.id} className="flex items-center gap-3 px-4 py-3">
              <span className="w-10 font-semibold text-fg">v{version.version_no}</span>
              <span className="flex-1 text-xs text-fg-3">
                {formatDateTime(version.published_at)} · {users.data?.find((u) => u.id === version.published_by)?.name ?? "—"} ·{" "}
                {version.graph.nodes?.length ?? 0} nodes
              </span>
              {version.is_live ? (
                <Badge tone="green">Live</Badge>
              ) : confirming === version.id ? (
                <span className="flex gap-1.5">
                  <Button size="sm" onClick={() => setConfirming(null)}>
                    Cancel
                  </Button>
                  <Button
                    size="sm"
                    variant="primary"
                    loading={rollback.isPending}
                    onClick={() => rollback.mutate(version.id, { onSuccess: () => setConfirming(null) })}
                  >
                    Make live
                  </Button>
                </span>
              ) : (
                <Button size="sm" onClick={() => setConfirming(version.id)}>
                  Roll back to v{version.version_no}
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
      {rollback.isError && <Alert>{errorMessage(rollback.error)}</Alert>}
    </Modal>
  );
}
