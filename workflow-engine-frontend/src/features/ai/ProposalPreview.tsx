import { useEffect, useState, type ReactNode } from "react";

import type { AiProposal, Graph, GraphNode, TaskType, User } from "../../api/types";
import { Alert, Badge, Button, ButtonLink, ErrorAlert, JsonView, Spinner } from "../../components/ui";
import { ArchitectIcon, CheckIcon, CloseIcon, EditIcon, TrashIcon, WorkflowIcon } from "../../components/icons";
import { useUsers } from "../admin/api";
import { NODE_META, branchLabel, describeRules, prettyTemplate } from "../builder/graph";
import { NODE_ICONS } from "../builder/WorkflowNode";
import { useTaskTypes } from "../tasks/api";
import { ExecutionMap } from "../workflows/ExecutionMap";

/**
 * The latest validated proposal on the read-only canvas. Nothing here saves or publishes:
 * "Accept as draft" creates an unpublished workflow that a person opens, reviews and publishes.
 * While a change is being processed the previous proposal stays in view.
 */
export function ProposalPreview({
  proposal,
  workflowId,
  updating,
  lastTurnFailed,
  accepting,
  acceptError,
  onAccept,
  onDiscard,
  onRequestChanges,
}: {
  proposal: AiProposal | null | undefined;
  workflowId: string | null | undefined;
  updating: boolean;
  lastTurnFailed: boolean;
  accepting: boolean;
  acceptError: unknown;
  onAccept: () => void;
  onDiscard: () => void;
  onRequestChanges: () => void;
}) {
  const [selected, setSelected] = useState<string | null>(null);

  if (!proposal) {
    return (
      <div className="relative isolate flex h-full flex-col items-center justify-center gap-3 overflow-hidden p-8 text-center">
        <div aria-hidden className="ambient-mint pointer-events-none absolute inset-0 -z-20" />
        <div aria-hidden className="canvas-grid pointer-events-none absolute inset-0 -z-10" />
        <span className="flex size-10 items-center justify-center rounded-xl border border-line bg-surface text-fg-3">
          {updating ? <Spinner className="size-4.5 text-accent-fg" /> : <ArchitectIcon className="size-5" />}
        </span>
        <h2 className="text-sm font-semibold text-fg">
          {updating ? "Processing your request" : "Your workflow will appear here"}
        </h2>
        <p className="max-w-sm text-sm text-pretty text-fg-3">
          AI Architect first settles the reviewers, task forms and destinations it needs. Once it has them, the
          proposed workflow is drawn here for you to review.
        </p>
      </div>
    );
  }

  const graph = proposal.graph as Graph;
  const nodes = graph.nodes ?? [];
  const edges = graph.edges ?? [];
  const node = nodes.find((n) => n.id === selected) ?? null;
  const steps = nodes.length - 1;
  // Remounting on a new graph re-runs fit-to-view, so a modified proposal is framed like the first.
  const layoutKey = nodes.map((n) => `${n.id}@${n.position?.x},${n.position?.y}`).join("|");

  return (
    <div className="flex h-full min-h-0 flex-col">
      <header className="shrink-0 border-b border-line bg-surface px-4 py-3 sm:px-5">
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
          <h2 className="min-w-0 truncate text-[15px] font-semibold text-fg">{proposal.name}</h2>
          <div className="flex items-center gap-3 text-xs text-fg-3 tabular-nums">
            <Badge tone="green">
              <CheckIcon className="size-3" /> Passes validation
            </Badge>
            <span>
              {steps} step{steps === 1 ? "" : "s"}
            </span>
            <span>
              {edges.length} connection{edges.length === 1 ? "" : "s"}
            </span>
          </div>
        </div>
        {proposal.summary && (
          <p className="mt-1 max-w-3xl text-sm text-pretty whitespace-pre-line text-fg-2">{proposal.summary}</p>
        )}
        {lastTurnFailed && (
          <div className="mt-2.5">
            <Alert tone="amber">The last change could not be applied, so this is the previous valid workflow.</Alert>
          </div>
        )}
      </header>

      <div className="@container relative min-h-[320px] flex-1" aria-busy={updating}>
        <ExecutionMap
          key={layoutKey}
          graph={graph}
          selected={selected}
          onSelect={setSelected}
          label="Proposed workflow"
          controls="top-left"
        />
        {updating && (
          <div
            role="status"
            className="glass absolute top-3 left-1/2 z-10 flex -translate-x-1/2 items-center gap-2 rounded-full px-3 py-1.5 text-xs font-medium text-fg-2"
          >
            <Spinner className="size-3.5 text-accent-fg" /> Updating the workflow
          </div>
        )}
        {node && <NodeInspector node={node} graph={graph} onClose={() => setSelected(null)} />}

        <div className="pointer-events-none absolute inset-x-3 bottom-3 z-30 flex justify-end">
          <div className="glass pointer-events-auto flex max-w-full flex-wrap items-center justify-end gap-2 rounded-xl p-1.5">
            {workflowId ? (
              <>
                <span className="px-2 text-sm text-fg-2">Saved as an unpublished draft.</span>
                <ButtonLink to={`/workflows/${workflowId}`} variant="primary" icon={<WorkflowIcon className="size-4" />}>
                  Open in builder
                </ButtonLink>
              </>
            ) : (
              <>
                <span className="hidden px-2 text-xs text-fg-3 @3xl:inline">You publish it later from the builder.</span>
                <Button variant="ghost" icon={<EditIcon className="size-4" />} onClick={onRequestChanges}>
                  Request changes
                </Button>
                <Button variant="ghost" icon={<TrashIcon className="size-4" />} onClick={onDiscard}>
                  Discard
                </Button>
                <Button
                  variant="primary"
                  loading={accepting}
                  disabled={updating}
                  title={updating ? "Wait for the current change to finish" : undefined}
                  icon={<CheckIcon className="size-4" />}
                  onClick={onAccept}
                >
                  Accept as draft
                </Button>
              </>
            )}
          </div>
        </div>
      </div>
      {acceptError != null && (
        <div className="shrink-0 border-t border-line px-4 py-2.5">
          <ErrorAlert error={acceptError} />
        </div>
      )}
    </div>
  );
}

function NodeInspector({ node, graph, onClose }: { node: GraphNode; graph: Graph; onClose: () => void }) {
  const users = useUsers();
  const taskTypes = useTaskTypes();
  const Icon = NODE_ICONS[node.type];
  const exits = (graph.edges ?? []).filter((edge) => edge.source === node.id);
  const name = (id: string) => (graph.nodes ?? []).find((n) => n.id === id)?.label || id;
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => event.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <aside
      aria-label="Step details"
      className="absolute top-3 right-3 bottom-20 z-20 flex w-[min(20rem,calc(100%-1.5rem))] flex-col overflow-hidden rounded-lg border border-line bg-surface shadow-lg"
    >
      <div className="flex items-start gap-2.5 border-b border-line p-3">
        <span className={`flex size-7 shrink-0 items-center justify-center rounded-md ring-1 ring-inset ${NODE_META[node.type].iconTone}`}>
          <Icon className="size-4" />
        </span>
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-semibold text-fg">{node.label || NODE_META[node.type].title}</p>
          <p className="text-[11px] text-fg-3">{NODE_META[node.type].title}</p>
        </div>
        <Button variant="ghost" size="sm" aria-label="Close step details" icon={<CloseIcon className="size-4" />} onClick={onClose} />
      </div>
      <dl className="min-h-0 flex-1 space-y-3 overflow-auto p-3 text-sm">
        {nodeRows(node, users.data ?? [], taskTypes.data ?? []).map(([label, value]) => (
          <div key={label}>
            <dt className="text-[11px] font-medium text-fg-3">{label}</dt>
            <dd className="mt-0.5 break-words text-fg-2">{value}</dd>
          </div>
        ))}
        {exits.length > 0 && (
          <div>
            <dt className="text-[11px] font-medium text-fg-3">Next</dt>
            <dd className="mt-0.5 space-y-0.5 text-fg-2">
              {exits.map((edge) => (
                <p key={edge.id}>
                  <span className="font-medium">{branchLabel(edge.handle)}</span> → {name(edge.target)}
                </p>
              ))}
            </dd>
          </div>
        )}
      </dl>
    </aside>
  );
}

function nodeRows(node: GraphNode, users: User[], taskTypes: TaskType[]): [string, ReactNode][] {
  switch (node.type) {
    case "trigger":
      return [["Starts when", "Another system sends a JSON request to the workflow's start URL."]];
    case "condition":
      return [
        ["Checks", describeRules(node.config)],
        ["Rules", <JsonView key="rules" value={node.config} />],
      ];
    case "webhook": {
      const config = node.config;
      return [
        ["Request", <span key="req" className="font-mono text-xs">{config.method} {config.url}</span>],
        ["Retries", `${config.max_attempts ?? 3} attempts, ${config.backoff_seconds ?? 2}s apart, ${config.timeout_seconds ?? 10}s timeout`],
        ...(config.headers && Object.keys(config.headers).length
          ? ([["Headers", <JsonView key="h" value={config.headers} />]] as [string, ReactNode][])
          : []),
        ["Body", <JsonView key="b" value={config.body ?? null} />],
      ];
    }
    case "task": {
      const config = node.config;
      const who = config.assignee;
      const assignee =
        who.mode === "static"
          ? (users.find((u) => u.id === who.user_id)?.name ?? "Unknown user")
          : `From the request: ${prettyTemplate(who.template)}`;
      return [
        ["Form", taskTypes.find((t) => t.id === config.task_type_id)?.name ?? "Unknown form"],
        ["Assigned to", assignee],
        ["Task title", config.title],
        ...(config.instructions ? ([["Instructions", config.instructions]] as [string, ReactNode][]) : []),
        ...(config.context?.length
          ? ([
              [
                "Shown to the reviewer",
                <ul key="ctx" className="space-y-0.5">
                  {config.context.map((item) => (
                    <li key={item.label}>
                      {item.label}: <span className="font-mono text-xs">{prettyTemplate(item.value)}</span>
                    </li>
                  ))}
                </ul>,
              ],
            ] as [string, ReactNode][])
          : []),
      ];
    }
  }
}
