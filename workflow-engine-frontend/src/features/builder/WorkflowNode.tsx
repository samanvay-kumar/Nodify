import { Handle, Position, type NodeProps } from "@xyflow/react";
import type { ComponentType, SVGProps } from "react";

import type { GraphNode, NodeType } from "../../api/types";
import { AlertIcon, BoltIcon, BranchIcon, CheckIcon, GlobeIcon, PersonIcon, PlusIcon } from "../../components/icons";
import { classNames } from "../../lib/utils";
import { useUsers } from "../admin/api";
import { useTaskTypes } from "../tasks/api";
import { branchLabel, describeRules, isNegativeBranch, NODE_META, type ExecutionState, type FlowNode } from "./graph";

export const NODE_ICONS: Record<NodeType, ComponentType<SVGProps<SVGSVGElement>>> = {
  trigger: BoltIcon,
  condition: BranchIcon,
  webhook: GlobeIcon,
  task: PersonIcon,
};

/** One canvas node: coloured by type, readable summary, named branches and a quick way to add the next step. */
const EXECUTION: Record<ExecutionState, { frame: string; chip: string; label: string }> = {
  success: { frame: "border-emerald-500 ring-2 ring-emerald-500/25", chip: "bg-emerald-50 text-emerald-700", label: "Succeeded" },
  failed: { frame: "border-red-500 ring-2 ring-red-500/25", chip: "bg-red-50 text-red-700", label: "Failed" },
  waiting: { frame: "border-amber-500 ring-2 ring-amber-500/25", chip: "bg-amber-50 text-amber-800", label: "Paused" },
  running: { frame: "border-sky-500 ring-2 ring-sky-500/25", chip: "bg-sky-50 text-sky-700", label: "Running" },
  skipped: { frame: "border-line border-dashed opacity-60", chip: "bg-muted text-fg-3", label: "Not run" },
};

export function WorkflowNode({ data, selected }: NodeProps<FlowNode>) {
  const { node, issues, view, execution } = data;
  const meta = NODE_META[node.type];
  const Icon = NODE_ICONS[node.type];
  const run = execution ? EXECUTION[execution] : null;

  return (
    <div
      style={{ width: 240 }}
      className={classNames(
        "rounded-lg border bg-surface text-left shadow-sm transition-shadow",
        run
          ? classNames(run.frame, selected && "shadow-lg outline-2 outline-offset-2 outline-accent")
          : classNames(
              "border-t-4",
              meta.accent,
              selected
                ? "border-x-accent border-b-accent shadow-md ring-2 ring-accent/30"
                : issues.length > 0
                  ? "border-x-red-300 border-b-red-300"
                  : "border-x-line border-b-line",
            ),
      )}
    >
      {node.type !== "trigger" && (
        <Handle type="target" position={Position.Left} className="!size-3 !border-2 !border-surface !bg-fg-4" />
      )}
      <div className="flex items-start gap-2.5 px-3 pt-3">
        <span className={classNames("flex size-7 shrink-0 items-center justify-center rounded-md ring-1 ring-inset", meta.iconTone)}>
          <Icon className="size-4" />
        </span>
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-semibold text-fg">{node.label || meta.title}</p>
          <p className="truncate text-[11px] text-fg-3">{meta.title}</p>
        </div>
        {run ? (
          <span className={classNames("rounded-full px-1.5 py-0.5 text-[10px] font-semibold whitespace-nowrap", run.chip)}>
            {run.label}
          </span>
        ) : issues.length > 0 ? (
          <span
            title={`${issues.length} problem${issues.length === 1 ? "" : "s"} to fix`}
            className="flex items-center gap-1 rounded-full bg-red-50 px-1.5 py-0.5 text-[10px] font-semibold text-red-700"
          >
            <AlertIcon className="size-3" />
            {issues.length}
          </span>
        ) : (
          view?.ready && (
            <span title="Configured" className="rounded-full bg-emerald-50 p-0.5 text-emerald-600">
              <CheckIcon className="size-3" />
            </span>
          )
        )}
      </div>
      <p className="line-clamp-2 px-3 pt-1.5 pb-2.5 text-xs leading-snug text-fg-2">
        <NodeSummary node={node} />
      </p>
      <div className="border-t border-line py-1">
        {meta.handles.map((handle) => {
          const open = view && !view.connected.includes(handle);
          return (
            <div key={handle} className="relative flex h-7 items-center justify-end pr-4 text-[11px] font-medium text-fg-3">
              <span className={isNegativeBranch(handle) ? "text-red-600" : undefined}>{branchLabel(handle)}</span>
              <Handle
                type="source"
                id={handle}
                position={Position.Right}
                className={classNames(
                  "!size-3 !border-2 !border-surface",
                  isNegativeBranch(handle) ? "!bg-rose-500" : handle === "next" ? "!bg-sky-500" : "!bg-emerald-500",
                )}
              />
              {open && (
                <button
                  type="button"
                  aria-label={`Add a step: ${branchLabel(handle)} from ${node.label || meta.title}`}
                  onClick={(event) => {
                    // Keep the click from also selecting the node, which would close the chooser.
                    event.stopPropagation();
                    view.onAddStep(node.id, handle, event.currentTarget.getBoundingClientRect());
                  }}
                  className="nodrag nopan absolute left-full ml-3.5 flex items-center gap-1 rounded-full border border-dashed border-line-strong bg-surface px-2 py-0.5 text-[11px] font-medium whitespace-nowrap text-fg-2 shadow-xs hover:border-accent hover:text-accent"
                >
                  <PlusIcon className="size-3" />
                  Add step
                </button>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}

function NodeSummary({ node }: { node: GraphNode }) {
  const users = useUsers();
  const taskTypes = useTaskTypes();
  switch (node.type) {
    case "trigger":
      return <>Starts when a request arrives at this workflow's URL</>;
    case "condition":
      return <>{describeRules(node.config)}</>;
    case "webhook": {
      if (!node.config.url) return <span className="text-fg-4">No URL yet</span>;
      let target = node.config.url;
      try {
        target = new URL(node.config.url).host;
      } catch {
        // Templated or partial URLs are shown as written.
      }
      return (
        <>
          {node.config.method ?? "POST"} to {target}
        </>
      );
    }
    case "task": {
      const assignee = node.config.assignee;
      const who =
        assignee.mode === "static"
          ? users.data?.find((u) => u.id === assignee.user_id)?.name
          : assignee.template && "a person from the data";
      const form = taskTypes.data?.find((t) => t.id === node.config.task_type_id)?.name;
      if (!form && !who) return <span className="text-fg-4">Choose a form and an assignee</span>;
      return (
        <>
          {form ?? "No form yet"} · {who ? `assigned to ${who}` : "no assignee yet"}
        </>
      );
    }
  }
}
