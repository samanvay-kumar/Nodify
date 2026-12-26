import { Link } from "react-router";

import type { Overview, RunCounts, WorkflowSummary } from "../../api/types";
import { AlertIcon, HistoryIcon, PlusIcon, TaskIcon, WorkflowIcon } from "../../components/icons";
import {
  Badge,
  ButtonLink,
  Card,
  EmptyState,
  ErrorState,
  LoadingState,
  Page,
  PageHeader,
  Stat,
  StatusBadge,
} from "../../components/ui";
import { formatDuration, timeAgo } from "../../lib/utils";
import { useSession } from "../auth/api";
import { useNeedsReassignment, useTasks } from "../tasks/api";
import { useOverview, useWorkflows } from "../workflows/api";

/** The admin landing page: what is running, what failed and what is waiting for people. */
export function OverviewPage() {
  const overview = useOverview();
  const workflows = useWorkflows();
  const session = useSession();
  const name = session.data?.kind === "tenant_user" ? session.data.tenant.name : "Your organisation";

  if (overview.isPending) return <LoadingState />;
  if (overview.isError) return <ErrorState error={overview.error} onRetry={() => void overview.refetch()} />;
  const data = overview.data;
  const runs = data.runs;

  return (
    <Page wide>
      <PageHeader
        title="Overview"
        description={`${name}: how your workflows are running and what needs a person.`}
        actions={
          <ButtonLink to="/workflows" variant="primary" icon={<WorkflowIcon className="size-4" />}>
            Workflows
          </ButtonLink>
        }
      />

      <section
        aria-label="Totals"
        className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-line bg-line shadow-xs md:grid-cols-3 xl:grid-cols-6"
      >
        <Stat
          label="Workflows"
          value={data.workflows_total}
          hint={`${data.workflows_published} published · ${data.workflows_archived} archived`}
          to="/workflows"
        />
        <Stat label="Executions" value={runs.total} hint={runs.active ? `${runs.active} in progress` : "All time"} />
        <Stat label="Succeeded" value={runs.success} tone="green" hint={rate(runs.success, runs)} />
        <Stat label="Failed" value={runs.failed} tone="red" hint={rate(runs.failed, runs)} />
        <Stat label="Paused" value={runs.paused} tone="amber" hint="Waiting for a decision" />
        <Stat
          label="Open tasks"
          value={data.open_tasks}
          tone="accent"
          hint={data.tasks_needing_reassignment ? `${data.tasks_needing_reassignment} need reassignment` : "Assigned to people"}
          to="/tasks?scope=all"
        />
      </section>

      <NeedsAttention runs={data.recent_runs} />

      <div className="mt-4 grid gap-4 lg:grid-cols-3">
        <Card title="Last 7 days" className="lg:col-span-2">
          <ActivityChart activity={data.activity} />
        </Card>
        <Card title="Status of all executions">
          <StatusDistribution runs={runs} />
        </Card>
      </div>

      <div className="mt-4 grid gap-4 lg:grid-cols-3">
        <Card
          title="Recent executions"
          className="lg:col-span-2"
          padded={false}
        >
          <RecentRuns runs={data.recent_runs} />
        </Card>
        <AttentionTasks />
      </div>

      <Card title="By workflow" className="mt-4" padded={false}>
        {workflows.isPending ? (
          <LoadingState />
        ) : workflows.isError ? (
          <ErrorState error={workflows.error} onRetry={() => void workflows.refetch()} />
        ) : (
          <WorkflowTable workflows={workflows.data.filter((w) => w.status === "active")} />
        )}
      </Card>
    </Page>
  );
}

/** Failed and paused runs among the recent ones, first, so they are acted on before anything else. */
function NeedsAttention({ runs }: { runs: Overview["recent_runs"] }) {
  const urgent = runs.filter((run) => run.status === "failed" || run.status === "paused").slice(0, 4);
  if (urgent.length === 0) return null;
  return (
    <section aria-label="Needs attention" className="mt-4 overflow-hidden rounded-lg border border-line bg-surface shadow-xs">
      <h2 className="border-b border-line px-4 py-2.5 text-sm font-semibold text-fg">Needs attention</h2>
      <ul className="divide-y divide-line">
        {urgent.map((run) => (
          <li key={run.id}>
            <Link to={`/runs/${run.id}`} className="flex items-center gap-3 px-4 py-2.5 text-sm transition-colors hover:bg-subtle">
              <StatusBadge status={run.status} />
              <span className="min-w-0 flex-1 truncate font-medium text-fg">{run.workflow_name}</span>
              <span className="hidden text-xs text-fg-3 sm:inline">
                {run.status === "failed" ? "See which step failed" : "Waiting for a decision"}
              </span>
              <span className="w-20 text-right text-xs text-fg-3">{timeAgo(run.created_at)}</span>
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}

function rate(part: number, runs: RunCounts): string {
  const finished = runs.success + runs.failed;
  return finished ? `${Math.round((part / finished) * 100)}% of finished runs` : "No finished runs yet";
}

const DAY = new Intl.DateTimeFormat(undefined, { weekday: "short" });

function ActivityChart({ activity }: { activity: Overview["activity"] }) {
  const peak = Math.max(1, ...activity.map((d) => d.success + d.failed + d.other));
  const total = activity.reduce((sum, d) => sum + d.success + d.failed + d.other, 0);
  if (total === 0) {
    return <EmptyState compact icon={<HistoryIcon />} title="No executions this week" description="Runs started by HTTP requests or the Run button appear here." />;
  }
  return (
    <figure>
      <div className="flex h-40 items-end gap-2 sm:gap-4" aria-hidden>
        {activity.map((day) => {
          const count = day.success + day.failed + day.other;
          return (
            <div key={day.day} className="flex h-full flex-1 flex-col items-center justify-end gap-1">
              <span className="text-[11px] text-fg-3 tabular-nums">{count || ""}</span>
              <div
                className="flex w-full max-w-10 flex-col-reverse overflow-hidden rounded-sm bg-muted"
                style={{ height: `${Math.max(2, (count / peak) * 100)}%` }}
              >
                <span className="bg-emerald-500" style={{ height: `${(day.success / Math.max(count, 1)) * 100}%` }} />
                <span className="bg-red-500" style={{ height: `${(day.failed / Math.max(count, 1)) * 100}%` }} />
                <span className="bg-amber-400" style={{ height: `${(day.other / Math.max(count, 1)) * 100}%` }} />
              </div>
            </div>
          );
        })}
      </div>
      <div className="mt-2 flex gap-2 sm:gap-4" aria-hidden>
        {activity.map((day) => (
          <span key={day.day} className="flex-1 text-center text-[11px] text-fg-3">
            {DAY.format(new Date(`${day.day}T12:00:00`))}
          </span>
        ))}
      </div>
      <figcaption className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-xs text-fg-3">
        <Legend className="bg-emerald-500" label="Succeeded" />
        <Legend className="bg-red-500" label="Failed" />
        <Legend className="bg-amber-400" label="In progress or paused" />
        <span className="ml-auto">{total} this week</span>
      </figcaption>
      {/* A table ignores overflow clipping, so the visually hidden wrapper is a div. */}
      <div className="sr-only">
      <table>
        <caption>Executions per day</caption>
        <thead>
          <tr>
            <th>Day</th>
            <th>Succeeded</th>
            <th>Failed</th>
            <th>Other</th>
          </tr>
        </thead>
        <tbody>
          {activity.map((d) => (
            <tr key={d.day}>
              <td>{d.day}</td>
              <td>{d.success}</td>
              <td>{d.failed}</td>
              <td>{d.other}</td>
            </tr>
          ))}
        </tbody>
      </table>
      </div>
    </figure>
  );
}

function Legend({ className, label }: { className: string; label: string }) {
  return (
    <span className="flex items-center gap-1.5">
      <span className={`size-2 rounded-sm ${className}`} aria-hidden />
      {label}
    </span>
  );
}

function StatusDistribution({ runs }: { runs: RunCounts }) {
  const parts = [
    { label: "Succeeded", value: runs.success, color: "bg-emerald-500" },
    { label: "Failed", value: runs.failed, color: "bg-red-500" },
    { label: "Paused", value: runs.paused, color: "bg-amber-400" },
    { label: "Queued or running", value: runs.active, color: "bg-sky-500" },
  ];
  if (runs.total === 0) return <p className="text-sm text-fg-3">No executions yet.</p>;
  return (
    <div>
      <div className="flex h-2.5 overflow-hidden rounded-full bg-muted" aria-hidden>
        {parts.map((p) => (
          <span key={p.label} className={p.color} style={{ width: `${(p.value / runs.total) * 100}%` }} />
        ))}
      </div>
      <dl className="mt-4 space-y-2.5 text-sm">
        {parts.map((p) => (
          <div key={p.label} className="flex items-center gap-2">
            <span className={`size-2 rounded-sm ${p.color}`} aria-hidden />
            <dt className="flex-1 text-fg-2">{p.label}</dt>
            <dd className="font-medium text-fg tabular-nums">{p.value}</dd>
            <dd className="w-10 text-right text-xs text-fg-3 tabular-nums">{Math.round((p.value / runs.total) * 100)}%</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

function RecentRuns({ runs }: { runs: Overview["recent_runs"] }) {
  if (runs.length === 0) {
    return <EmptyState compact icon={<HistoryIcon />} title="No executions yet" description="Publish a workflow and run it to see it here." />;
  }
  return (
    <ul className="divide-y divide-line">
      {runs.map((run) => (
        <li key={run.id}>
          <Link
            to={`/runs/${run.id}`}
            className="flex items-center gap-3 px-4 py-2.5 text-sm transition-colors hover:bg-subtle"
          >
            <StatusBadge status={run.status} />
            <span className="min-w-0 flex-1 truncate font-medium text-fg">{run.workflow_name}</span>
            <span className="hidden font-mono text-xs text-fg-3 sm:inline">v{run.version_no}</span>
            <span className="hidden w-16 text-right text-xs text-fg-3 tabular-nums md:inline">
              {run.finished_at ? formatDuration(run.created_at, run.finished_at) : ""}
            </span>
            <span className="w-20 text-right text-xs text-fg-3">{timeAgo(run.created_at)}</span>
          </Link>
        </li>
      ))}
    </ul>
  );
}

function AttentionTasks() {
  const open = useTasks(false, "open");
  const orphaned = useNeedsReassignment();
  const orphanIds = new Set(orphaned.data?.map((t) => t.id));
  const tasks = [...(orphaned.data ?? []), ...(open.data ?? []).filter((t) => !orphanIds.has(t.id))].slice(0, 6);
  return (
    <Card
      title="Waiting for people"
      padded={false}
      actions={
        <Link to="/tasks?scope=all" className="text-xs font-medium text-accent hover:underline">
          All tasks
        </Link>
      }
    >
      {open.isPending ? (
        <LoadingState />
      ) : tasks.length === 0 ? (
        <EmptyState compact icon={<TaskIcon />} title="Nothing waiting" description="No run is paused at a human task." />
      ) : (
        <ul className="divide-y divide-line">
          {tasks.map((task) => (
            <li key={task.id}>
              <Link
                to={`/tasks/${task.id}`}
                className="group flex items-center gap-3 px-4 py-2.5 transition-colors hover:bg-subtle"
              >
                <span className="min-w-0 flex-1">
                  <span className="flex items-center gap-2">
                    <span className="min-w-0 flex-1 truncate text-sm font-medium text-fg">{task.title}</span>
                    {orphanIds.has(task.id) && (
                      <Badge tone="red">
                        <AlertIcon className="size-3" /> Reassign
                      </Badge>
                    )}
                  </span>
                  <span className="mt-0.5 block truncate text-xs text-fg-3">
                    {task.workflow_name}, assigned to {task.assignee_name}, {timeAgo(task.created_at)}
                  </span>
                </span>
                <span className="shrink-0 rounded-md border border-line-strong px-2 py-1 text-xs font-medium text-fg-2 transition-colors group-hover:border-accent/50 group-hover:text-accent-fg">
                  {orphanIds.has(task.id) ? "Reassign" : "Open"}
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function WorkflowTable({ workflows }: { workflows: WorkflowSummary[] }) {
  if (workflows.length === 0) {
    return (
      <EmptyState
        compact
        icon={<WorkflowIcon />}
        title="No active workflows"
        action={<ButtonLink to="/workflows?new=1" variant="primary" icon={<PlusIcon className="size-4" />}>New workflow</ButtonLink>}
      />
    );
  }
  return (
    <div className="overflow-x-auto">
      <table className="min-w-full text-sm">
        <thead className="bg-subtle/60 text-xs text-fg-3">
          <tr>
            <th scope="col" className="px-4 py-2 text-left font-medium">Workflow</th>
            <th scope="col" className="px-4 py-2 text-right font-medium">Runs</th>
            <th scope="col" className="px-4 py-2 text-right font-medium">Succeeded</th>
            <th scope="col" className="px-4 py-2 text-right font-medium">Failed</th>
            <th scope="col" className="px-4 py-2 text-right font-medium">Paused</th>
            <th scope="col" className="px-4 py-2 text-left font-medium">Latest</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-line">
          {workflows.map((w) => (
            <tr key={w.id} className="transition-colors hover:bg-subtle/70">
              <td className="px-4 py-2.5">
                <Link to={`/workflows/${w.id}/runs`} className="font-medium text-fg hover:text-accent">
                  {w.name}
                </Link>
                <span className="ml-2 font-mono text-xs text-fg-3">{w.live_version_no ? `v${w.live_version_no}` : "draft"}</span>
              </td>
              <td className="px-4 py-2.5 text-right tabular-nums">{w.runs?.total ?? 0}</td>
              <td className="px-4 py-2.5 text-right text-emerald-700 tabular-nums">{w.runs?.success ?? 0}</td>
              <td className="px-4 py-2.5 text-right text-red-700 tabular-nums">{w.runs?.failed ?? 0}</td>
              <td className="px-4 py-2.5 text-right text-amber-700 tabular-nums">{w.runs?.paused ?? 0}</td>
              <td className="px-4 py-2.5 whitespace-nowrap">
                {w.last_run ? (
                  <Link to={`/runs/${w.last_run.id}`} className="inline-flex items-center gap-2 hover:underline">
                    <StatusBadge status={w.last_run.status} />
                    <span className="text-xs text-fg-3">{timeAgo(w.last_run.created_at)}</span>
                  </Link>
                ) : (
                  <span className="text-xs text-fg-3">Never run</span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
