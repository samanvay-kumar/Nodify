import { Link, useParams, useSearchParams } from "react-router";

import type { TaskStatus, TaskSummary } from "../../api/types";
import { ChevronLeftIcon, TaskIcon } from "../../components/icons";
import { Badge, EmptyState, ErrorState, LoadingState, PageHeader, StatusBadge, Tabs } from "../../components/ui";
import { classNames, formatDateTime, formatValue, timeAgo } from "../../lib/utils";
import { useTenantUser } from "../auth/api";
import { useTasks } from "./api";
import { TaskReview } from "./TaskReview";

const STATUS_TABS: { value: TaskStatus | "all"; label: string }[] = [
  { value: "open", label: "Open" },
  { value: "completed", label: "Completed" },
  { value: "rejected", label: "Rejected" },
  { value: "all", label: "All" },
];

/**
 * The reviewer's inbox. On wide screens the list stays beside the selected task; on small screens
 * the list and the task are separate views, and the task view links back to the list.
 * Filters live in the URL, so selecting a task keeps them.
 */
export function TasksPage() {
  const user = useTenantUser();
  const { taskId } = useParams();
  const [params, setParams] = useSearchParams();
  const status = (STATUS_TABS.find((t) => t.value === params.get("status"))?.value ?? "open") as TaskStatus | "all";
  const everyone = user.role === "admin" && params.get("scope") === "all";
  const tasks = useTasks(!everyone, status === "all" ? "" : status);
  const query = params.toString() ? `?${params.toString()}` : "";

  const setFilter = (key: "status" | "scope", value: string | null) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next, { replace: true });
  };

  return (
    <div className="mx-auto w-full max-w-7xl px-4 py-6 sm:px-6 lg:px-8">
      <div className={classNames(taskId && "hidden lg:block")}>
        <PageHeader
          title={everyone ? "All tasks" : "Your tasks"}
          description={
            everyone
              ? "Every human step in the organisation, newest first."
              : "Each open task pauses a workflow until you complete or reject it."
          }
          actions={
            user.role === "admin" && (
              <Tabs
                value={everyone ? "all" : "mine"}
                options={[
                  { value: "mine", label: "Assigned to me" },
                  { value: "all", label: "Everyone" },
                ]}
                onChange={(value) => setFilter("scope", value === "all" ? "all" : null)}
              />
            )
          }
        />
      </div>
      {taskId && (
        <Link
          to={`/tasks${query}`}
          className="mb-3 inline-flex items-center gap-1 text-sm font-medium text-fg-3 hover:text-fg lg:hidden"
        >
          <ChevronLeftIcon className="size-4" /> Inbox
        </Link>
      )}

      <div className="grid items-start gap-4 lg:grid-cols-[minmax(19rem,24rem)_1fr]">
        <section
          aria-label="Task list"
          className={classNames(
            "overflow-hidden rounded-lg border border-line bg-surface shadow-xs lg:sticky lg:top-4",
            taskId && "hidden lg:block",
          )}
        >
          <div className="border-b border-line p-2">
            <Tabs
              value={status}
              options={STATUS_TABS}
              onChange={(value) => setFilter("status", value === "open" ? null : value)}
            />
          </div>
          <div className="max-h-[calc(100vh-14rem)] overflow-y-auto">
            {tasks.isPending ? (
              <LoadingState />
            ) : tasks.isError ? (
              <ErrorState error={tasks.error} onRetry={() => void tasks.refetch()} />
            ) : tasks.data.length === 0 ? (
              <EmptyState
                compact
                icon={<TaskIcon />}
                title={status === "open" ? "You're all caught up" : "No tasks here"}
                description={status === "open" ? "New tasks appear here when a run reaches a human step." : undefined}
              />
            ) : (
              <ul className="divide-y divide-line">
                {tasks.data.map((task) => (
                  <InboxItem
                    key={task.id}
                    task={task}
                    selected={task.id === taskId}
                    mine={task.assignee_id === user.id}
                    href={`/tasks/${task.id}${query}`}
                  />
                ))}
              </ul>
            )}
          </div>
        </section>

        <div className={classNames(!taskId && "hidden lg:block")}>
          {taskId ? (
            <TaskReview key={taskId} taskId={taskId} />
          ) : (
            <div className="rounded-lg border border-dashed border-line-strong">
              <EmptyState
                icon={<TaskIcon />}
                title="Select a task"
                description="Its request details, instructions and decision appear here."
              />
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

function InboxItem({
  task,
  selected,
  mine,
  href,
}: {
  task: TaskSummary;
  selected: boolean;
  mine: boolean;
  href: string;
}) {
  const summary = (task.context ?? []).slice(0, 2);
  return (
    <li>
      <Link
        to={href}
        aria-current={selected ? "page" : undefined}
        className={classNames(
          "group relative block px-4 py-3 transition-colors focus-visible:bg-subtle focus-visible:outline-none",
          selected ? "bg-accent/[0.06]" : "hover:bg-subtle/70",
        )}
      >
        {selected && <span className="absolute inset-y-0 left-0 w-0.5 bg-accent" aria-hidden />}
        <div className="flex items-start gap-2">
          <p className="min-w-0 flex-1 text-sm font-medium break-words text-fg">{task.title}</p>
          <span className="shrink-0 text-xs text-fg-3" title={formatDateTime(task.created_at)}>
            {timeAgo(task.created_at)}
          </span>
        </div>
        <p className="mt-0.5 truncate text-xs text-fg-3">{task.workflow_name}</p>
        {summary.length > 0 && (
          <dl className="mt-1.5 space-y-0.5 text-xs">
            {summary.map((item) => (
              <div key={item.label} className="flex gap-1.5">
                <dt className="shrink-0 text-fg-3">{item.label}:</dt>
                <dd className="truncate text-fg-2">{formatValue(item.value)}</dd>
              </div>
            ))}
          </dl>
        )}
        <div className="mt-2 flex flex-wrap items-center gap-1.5">
          <StatusBadge status={task.status} />
          <span className="truncate text-xs text-fg-3">{mine ? "You" : task.assignee_name}</span>
          {!task.assignee_active && <Badge tone="red">Assignee inactive</Badge>}
          {task.status === "open" && mine && (
            <span className="ml-auto rounded-md bg-accent px-2 py-0.5 text-xs font-medium text-on-accent">Review</span>
          )}
        </div>
      </Link>
    </li>
  );
}
