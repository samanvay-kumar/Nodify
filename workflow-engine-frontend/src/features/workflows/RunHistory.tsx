// Run history: the paged run list of one workflow and the step-by-step detail of one run.
import { lazy, Suspense, useState, type ReactNode } from "react";
import { Link, useParams } from "react-router";

import type { GraphNode, Operator, Rule, RuleGroup, RunDetail, RunStatus, RunStep } from "../../api/types";
import { CheckIcon, ChevronRightIcon, CloseIcon, HistoryIcon, PlayIcon, WorkflowIcon } from "../../components/icons";
import {
  Alert,
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorState,
  JsonView,
  LoadingState,
  Page,
  PageHeader,
  Pagination,
  StatusBadge,
  Table,
  Tabs,
} from "../../components/ui";
import { classNames, fieldLabel, formatDateTime, formatDuration, formatValue, timeAgo } from "../../lib/utils";
import { OPERATORS, prettyTemplate } from "../builder/graph";
import { useRun, useRuns, useVersions, useWorkflow } from "./api";
import { RunWorkflowDialog } from "./RunWorkflowDialog";

// React Flow loads only when a run's map is shown, as it does for the builder.
const ExecutionMap = lazy(() => import("./ExecutionMap").then((m) => ({ default: m.ExecutionMap })));

const STATUS_FILTERS: { value: RunStatus | ""; label: string }[] = [
  { value: "", label: "All" },
  { value: "queued", label: "Queued" },
  { value: "running", label: "Running" },
  { value: "paused", label: "Paused" },
  { value: "success", label: "Succeeded" },
  { value: "failed", label: "Failed" },
];

const SOURCE_LABELS: Record<string, string> = { manual: "Run button", http: "HTTP request" };

/** Builder · Run history · Versions, the same three places from either page. */
function WorkflowLinks({ workflowId, current }: { workflowId: string; current: "runs" | "run" }) {
  const link = "inline-flex h-8 items-center gap-1.5 rounded-md px-2.5 text-xs font-medium transition-colors";
  return (
    <nav aria-label="Workflow" className="flex flex-wrap items-center gap-1">
      <Link to={`/workflows/${workflowId}`} className={classNames(link, "text-fg-2 hover:bg-muted hover:text-fg")}>
        <WorkflowIcon className="size-3.5" /> Builder
      </Link>
      <Link
        to={`/workflows/${workflowId}/runs`}
        aria-current={current === "runs" ? "page" : undefined}
        className={classNames(link, current === "runs" ? "bg-muted text-fg" : "text-fg-2 hover:bg-muted hover:text-fg")}
      >
        <HistoryIcon className="size-3.5" /> Run history
      </Link>
      <Link to={`/workflows/${workflowId}?versions`} className={classNames(link, "text-fg-2 hover:bg-muted hover:text-fg")}>
        Versions
      </Link>
    </nav>
  );
}

function Crumbs({ workflowId, name, children }: { workflowId: string; name?: string; children?: ReactNode }) {
  return (
    <>
      <Link to="/workflows" className="hover:text-fg">Workflows</Link>
      <ChevronRightIcon className="size-3 text-fg-4" />
      <Link to={`/workflows/${workflowId}/runs`} className="max-w-60 truncate hover:text-fg">{name ?? "…"}</Link>
      {children && (
        <>
          <ChevronRightIcon className="size-3 text-fg-4" />
          {children}
        </>
      )}
    </>
  );
}

export function RunsPage() {
  const { workflowId = "" } = useParams();
  const workflow = useWorkflow(workflowId);
  const [status, setStatus] = useState<RunStatus | "">("");
  const [page, setPage] = useState(1);
  const [running, setRunning] = useState(false);
  const runs = useRuns(workflowId, status, page);
  const live = workflow.data?.live_version_no;
  const archived = workflow.data?.status === "archived";

  return (
    <Page wide>
      <PageHeader
        eyebrow={<Crumbs workflowId={workflowId} name={workflow.data?.name} />}
        title="Run history"
        description="Each run keeps the version that was live when its request arrived. Open a run to follow every step."
        actions={
          <>
            <WorkflowLinks workflowId={workflowId} current="runs" />
            <Button
              icon={<PlayIcon className="size-4 text-accent" />}
              disabled={!live || archived}
              title={archived ? "Restore the workflow to run it" : live ? `Run published version v${live}` : "Publish a version first"}
              onClick={() => setRunning(true)}
            >
              Run workflow
            </Button>
          </>
        }
      />
      <div className="mb-3 overflow-x-auto">
        <Tabs
          value={status}
          options={STATUS_FILTERS}
          onChange={(value) => {
            setStatus(value);
            setPage(1);
          }}
        />
      </div>
      <Card padded={false}>
        {runs.isPending ? (
          <LoadingState />
        ) : runs.isError ? (
          <ErrorState error={runs.error} onRetry={() => void runs.refetch()} />
        ) : runs.data.items.length === 0 ? (
          <EmptyState
            icon={<HistoryIcon />}
            title={status ? "No runs with this status" : "No runs yet"}
            description={
              status
                ? "Try another filter."
                : "Runs appear here when a request reaches the start URL or someone uses Run workflow."
            }
          />
        ) : (
          <>
            <Table head={["Run", "Status", "Version", "Started by", "Started", "Completed", "Duration", ""]}>
              {runs.data.items.map((run) => (
                <tr key={run.id}>
                  <td className="px-4 py-2.5">
                    <Link to={`/runs/${run.id}`} className="font-mono text-xs font-medium text-accent hover:underline">
                      {run.id.slice(0, 8)}
                    </Link>
                  </td>
                  <td className="px-4 py-2.5">
                    <StatusBadge status={run.status} />
                  </td>
                  <td className="px-4 py-2.5 font-mono text-xs text-fg-2">v{run.version_no}</td>
                  <td className="px-4 py-2.5 text-xs whitespace-nowrap text-fg-2">
                    {run.source ? SOURCE_LABELS[run.source] : <span className="text-fg-4">Not recorded</span>}
                  </td>
                  <td className="px-4 py-2.5 text-xs whitespace-nowrap text-fg-3" title={formatDateTime(run.created_at)}>
                    {timeAgo(run.created_at)}
                  </td>
                  <td className="px-4 py-2.5 text-xs whitespace-nowrap text-fg-3">
                    {run.finished_at ? formatDateTime(run.finished_at) : "—"}
                  </td>
                  <td className="px-4 py-2.5 text-xs text-fg-3 tabular-nums">
                    {run.finished_at ? formatDuration(run.created_at, run.finished_at) : "—"}
                  </td>
                  <td className="px-4 py-2.5 text-right">
                    <Link to={`/runs/${run.id}`} className="text-xs font-medium text-accent hover:underline">
                      Details
                    </Link>
                  </td>
                </tr>
              ))}
            </Table>
            <Pagination page={page} pageSize={runs.data.page_size} total={runs.data.total} onChange={setPage} />
          </>
        )}
      </Card>
      {running && <RunWorkflowDialog workflowId={workflowId} onClose={() => setRunning(false)} />}
    </Page>
  );
}

export function RunDetailPage() {
  const { runId = "" } = useParams();
  const run = useRun(runId);
  const versions = useVersions(run.data?.workflow_id ?? "");
  const workflow = useWorkflow(run.data?.workflow_id ?? "");
  const [selected, setSelected] = useState<string | null>(null);

  if (run.isPending) return <LoadingState />;
  if (run.isError) return <ErrorState error={run.error} onRetry={() => void run.refetch()} />;
  const data = run.data;
  // Everything is drawn from the version the run was pinned to, never from today's draft.
  const graph = versions.data?.find((v) => v.version_no === data.version_no)?.graph;
  const labels = new Map(graph?.nodes?.map((n) => [n.id, n.label || n.id]) ?? []);
  const selectedNode = graph?.nodes?.find((n) => n.id === selected);
  const selectedSteps = data.steps.filter((s) => s.node_id === selected);

  return (
    <Page wide>
      <PageHeader
        eyebrow={
          <Crumbs workflowId={data.workflow_id} name={workflow.data?.name}>
            <span className="font-mono">{data.id.slice(0, 8)}</span>
          </Crumbs>
        }
        title={
          <span className="flex flex-wrap items-center gap-3">
            {workflow.data?.name ?? "Run"}
            <StatusBadge status={data.status} />
          </span>
        }
        actions={<WorkflowLinks workflowId={data.workflow_id} current="run" />}
      />

      <dl className="mb-4 grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-line bg-line text-sm sm:grid-cols-3 lg:grid-cols-6">
        <Fact label="Run ID"><span className="font-mono text-xs">{data.id}</span></Fact>
        <Fact label="Version">v{data.version_no}{data.version_no !== workflow.data?.live_version_no && workflow.data?.live_version_no ? <span className="text-fg-3"> · live is v{workflow.data.live_version_no}</span> : null}</Fact>
        <Fact label="Started by">{data.source ? SOURCE_LABELS[data.source] : "Not recorded"}</Fact>
        <Fact label="Started">{formatDateTime(data.created_at)}</Fact>
        <Fact label="Completed">{data.finished_at ? formatDateTime(data.finished_at) : "—"}</Fact>
        <Fact label="Duration">{data.finished_at ? formatDuration(data.created_at, data.finished_at) : "In progress"}</Fact>
      </dl>
      <div className="mb-4">
        <Alert tone={RUN_SUMMARY[data.status].tone}>{RUN_SUMMARY[data.status].text}</Alert>
      </div>

      <Card
        title="Execution path"
        padded={false}
        actions={<MapLegend />}
      >
        <div className="h-[22rem] sm:h-[26rem]">
          {graph ? (
            <Suspense fallback={<LoadingState label="Loading the map…" />}>
              <ExecutionMap graph={graph} steps={data.steps} selected={selected} onSelect={setSelected} />
            </Suspense>
          ) : versions.isError ? (
            <ErrorState error={versions.error} />
          ) : (
            <LoadingState label="Loading version…" />
          )}
        </div>
        {selectedNode && (
          <div className="border-t border-line bg-subtle/50 px-4 py-3">
            <div className="flex items-center gap-2">
              <p className="text-sm font-semibold text-fg">{selectedNode.label || selectedNode.id}</p>
              <span className="text-xs text-fg-3">{STEP_TYPE[selectedNode.type]}</span>
              <button type="button" onClick={() => setSelected(null)} className="ml-auto text-xs font-medium text-fg-3 hover:text-fg">
                Close
              </button>
            </div>
            {selectedSteps.length === 0 ? (
              <p className="mt-1 text-sm text-fg-3">This step did not run in this execution.</p>
            ) : (
              <ol className="mt-1">
                {selectedSteps.map((step) => (
                  <StepRow
                    key={step.seq}
                    step={step}
                    label={labels.get(step.node_id) ?? step.node_id}
                    last
                    next={nextLabel(data, data.steps.indexOf(step), labels)}
                    node={selectedNode}
                    defaultOpen={step.node_type !== "condition"}
                  />
                ))}
              </ol>
            )}
          </div>
        )}
      </Card>

      <div className="mt-4 grid gap-4 lg:grid-cols-[1fr_24rem]">
        <Card title="Steps in order" padded={false}>
          {data.steps.length === 0 ? (
            <EmptyState compact title="Waiting for the worker" description="Steps appear here as the run progresses." />
          ) : (
            <ol className="px-4 py-2">
              {data.steps.map((step, index) => (
                <StepRow
                  key={step.seq}
                  step={step}
                  label={labels.get(step.node_id) ?? step.node_id}
                  last={index === data.steps.length - 1}
                  next={nextLabel(data, index, labels)}
                />
              ))}
            </ol>
          )}
        </Card>
        <div className="space-y-4">
          <Card title="Original request">
            <RequestValues payload={data.input_payload} />
          </Card>
          {data.output !== undefined && data.output !== null && (
            <Card title="Final output">
              <JsonView value={data.output} />
            </Card>
          )}
          {data.error && (
            <Card title="Failure">
              <p className="mb-2 text-sm text-red-700">{String((data.error as Record<string, unknown>).message ?? "The run failed.")}</p>
              <JsonView value={data.error} />
            </Card>
          )}
        </div>
      </div>
    </Page>
  );
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0 bg-surface px-3 py-2.5">
      <dt className="text-xs text-fg-3">{label}</dt>
      <dd className="mt-0.5 truncate text-fg" title={typeof children === "string" ? children : undefined}>{children}</dd>
    </div>
  );
}

function MapLegend() {
  const items = [
    ["bg-emerald-500", "Succeeded"],
    ["bg-red-500", "Failed"],
    ["bg-amber-500", "Paused"],
    ["bg-sky-500", "Running"],
    ["bg-fg-4", "Not run"],
  ];
  return (
    <ul className="hidden flex-wrap gap-3 text-xs text-fg-3 sm:flex" aria-label="Legend">
      {items.map(([color, label]) => (
        <li key={label} className="flex items-center gap-1.5">
          <span className={`size-2 rounded-full ${color}`} aria-hidden />
          {label}
        </li>
      ))}
    </ul>
  );
}

/** The request as labelled values, with the raw JSON one click away. */
function RequestValues({ payload }: { payload: RunDetail["input_payload"] }) {
  const entries = Object.entries(payload ?? {});
  if (entries.length === 0) return <p className="text-sm text-fg-3">The request had no data.</p>;
  return (
    <div className="space-y-3">
      <dl className="divide-y divide-line text-sm">
        {entries.slice(0, 12).map(([key, value]) => (
          <div key={key} className="grid grid-cols-[minmax(0,2fr)_minmax(0,3fr)] gap-3 py-1.5">
            <dt className="truncate font-mono text-xs leading-5 text-fg-3">{key}</dt>
            <dd className="break-words text-fg">{formatValue(value)}</dd>
          </div>
        ))}
      </dl>
      {entries.length > 12 && <p className="text-xs text-fg-3">{entries.length - 12} more fields in the JSON.</p>}
      <Technical label="Request JSON">
        <JsonView value={payload} />
      </Technical>
    </div>
  );
}

function Technical({ label, children, defaultOpen = false }: { label: string; children: ReactNode; defaultOpen?: boolean }) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <div>
      <button
        type="button"
        onClick={() => setOpen(!open)}
        aria-expanded={open}
        className="flex items-center gap-1 text-xs font-medium text-fg-3 hover:text-accent"
      >
        <ChevronRightIcon className={classNames("size-3.5 transition-transform", open && "rotate-90")} />
        {label}
      </button>
      {open && <div className="mt-2">{children}</div>}
    </div>
  );
}

/** The step that ran after this one, named for the branch it explains. */
function nextLabel(run: RunDetail, index: number, labels: Map<string, string>): string | undefined {
  const next = run.steps[index + 1];
  return next ? (labels.get(next.node_id) ?? next.node_id) : undefined;
}

const RUN_SUMMARY: Record<RunStatus, { tone: "green" | "amber" | "red" | "accent"; text: string }> = {
  queued: { tone: "accent", text: "Queued: the worker will start this run shortly." },
  running: { tone: "accent", text: "Running: this page updates as steps finish." },
  paused: { tone: "amber", text: "Paused: waiting for a person to complete or reject a task." },
  success: { tone: "green", text: "Finished successfully." },
  failed: { tone: "red", text: "Failed: the step marked in red explains why." },
};

const STEP_TONE: Record<RunStep["status"], string> = {
  running: "bg-sky-50 text-sky-700 ring-sky-200",
  waiting: "bg-amber-50 text-amber-700 ring-amber-200",
  success: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  failed: "bg-red-50 text-red-700 ring-red-200",
};

const STEP_TYPE: Record<string, string> = {
  trigger: "Trigger",
  condition: "Condition",
  webhook: "Webhook",
  task: "Human task",
};

function record(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : {};
}

/** One sentence on what a step did, from its stored output or error. */
function describeStep(step: RunStep): string {
  const output = record(step.output);
  const error = record(step.error);
  if (step.node_type === "webhook" && step.status !== "running") {
    const status = output.status_code;
    const attempts = Number(output.attempts ?? step.attempts);
    const tries = `${attempts} attempt${attempts === 1 ? "" : "s"}`;
    if (typeof status === "number" && status >= 200 && status < 300) return `The service answered HTTP ${status} after ${tries}.`;
    const last = typeof status === "number" ? `HTTP ${status}` : String(error.message ?? "no response");
    return `No successful answer after ${tries} (last: ${last}).`;
  }
  if (step.status === "failed") return String(error.message ?? "The step failed.");
  if (step.status === "running") return "In progress…";
  if (step.status === "waiting") return "Waiting for the assignee to decide.";
  switch (step.node_type) {
    case "trigger":
      return "Request received.";
    case "condition":
      return output.result ? "The rules matched, so the run went down “If true”." : "The rules did not match, so the run went down “If false”.";
    case "task":
      return output.decision === "reject" ? "The assignee rejected the task." : "The assignee completed the task.";
    default:
      return "Done.";
  }
}

function StepRow({
  step,
  label,
  last,
  next,
  node,
  defaultOpen = false,
}: {
  step: RunStep;
  label: string;
  last: boolean;
  /** The step that followed, so branch choices name where the run went. */
  next?: string;
  /** The node from the run's own version; given when the step is opened from the map. */
  node?: GraphNode;
  defaultOpen?: boolean;
}) {
  return (
    <li className="relative flex gap-3 pb-1">
      {!last && <span className="absolute top-8 bottom-0 left-[13px] w-px bg-line" aria-hidden />}
      <span
        className={classNames(
          "relative mt-2 flex size-7 shrink-0 items-center justify-center rounded-full text-xs font-semibold ring-1 ring-inset",
          STEP_TONE[step.status],
        )}
      >
        {step.seq}
      </span>
      <div className="min-w-0 flex-1 py-2">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <span className="font-medium text-fg">{label}</span>
          <span className="text-xs text-fg-3">{STEP_TYPE[step.node_type] ?? step.node_type}</span>
          <span className="ml-auto flex items-center gap-2 text-xs text-fg-3">
            {step.attempts > 1 && <span className="text-amber-700">{step.attempts} attempts</span>}
            {formatDuration(step.started_at, step.finished_at)}
          </span>
        </div>
        <p className={classNames("mt-0.5 text-sm", step.status === "failed" ? "text-red-700" : "text-fg-2")}>
          {describeStep(step)}
          {next && (step.node_type === "condition" || step.node_type === "task") && step.status === "success" && (
            <span className="text-fg-3"> Next: {next}.</span>
          )}
        </p>
        {step.node_type === "webhook" && <WebhookCall step={step} />}
        {step.node_type === "task" && <TaskDecision step={step} />}
        {node?.type === "condition" && step.status === "success" && (
          <ConditionExplanation step={step} rules={node.config} next={next} />
        )}
        <div className="mt-1">
          <Technical label="Technical details" defaultOpen={defaultOpen}>
          <div className="grid gap-3 md:grid-cols-2">
            <div>
              <p className="mb-1 text-xs font-medium text-fg-3">Input</p>
              <JsonView value={step.input} />
            </div>
            <div className="space-y-3">
              {step.output != null && (
                <div>
                  <p className="mb-1 text-xs font-medium text-fg-3">Output</p>
                  <JsonView value={step.output} />
                </div>
              )}
              {step.error && (
                <div>
                  <p className="mb-1 text-xs font-medium text-fg-3">Error</p>
                  <JsonView value={step.error} />
                </div>
              )}
            </div>
          </div>
          </Technical>
        </div>
      </div>
    </li>
  );
}

// --- Condition explanation ---------------------------------------------------------------

/** The server's replay of a condition step over its recorded values (see `conditions.explain`). */
interface ExplainedRule {
  left: unknown;
  op: Operator;
  right: unknown;
  /** null: short-circuit evaluation never reached this rule. */
  result: boolean | null;
}
interface ExplainedGroup {
  logic: "AND" | "OR";
  result: boolean | null;
  rules: (ExplainedRule | ExplainedGroup)[];
}

const isGroup = (item: unknown): item is ExplainedGroup | RuleGroup =>
  Boolean(item && typeof item === "object" && "rules" in item);

/**
 * Why a condition took its branch: each rule with the value the run actually compared, its outcome
 * and whether it was evaluated at all. Field names come from the rules as authored in the run's
 * version; values and outcomes only from what the server recorded. Nothing is guessed: without a
 * recorded explanation, only the overall result is shown.
 */
function ConditionExplanation({ step, rules, next }: { step: RunStep; rules: RuleGroup; next?: string }) {
  const tree = step.explanation as ExplainedGroup | null | undefined;
  const result = record(step.output).result === true;
  return (
    <div className="mt-2 space-y-2 rounded-lg border border-line bg-surface p-3">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm">
        <span className="text-fg-3">
          Result <Outcome value={result} />
        </span>
        <span className="text-fg-3">
          Branch <span className="font-medium text-fg">{result ? "If true" : "If false"}</span>
        </span>
        {next && (
          <span className="text-fg-3">
            Next step <span className="font-medium text-fg">{next}</span>
          </span>
        )}
      </div>
      {tree ? (
        <GroupExplanation group={tree} authored={rules} root />
      ) : (
        <p className="text-xs text-fg-3">Rule-by-rule results are not available for this step; the overall result is.</p>
      )}
      <Technical label="Rules as written">
        <JsonView value={rules} />
      </Technical>
    </div>
  );
}

function GroupExplanation({ group, authored, root = false }: { group: ExplainedGroup; authored?: RuleGroup; root?: boolean }) {
  const several = group.rules.length > 1;
  return (
    <div className={classNames(!root && "rounded-md border border-line p-2")}>
      {(several || !root) && (
        <p className="mb-1.5 flex items-center gap-2 text-xs text-fg-3">
          {group.logic === "AND" ? "All of these must pass" : "Any one of these must pass"}
          {!root && <Outcome value={group.result} />}
        </p>
      )}
      <ul className="space-y-1.5">
        {group.rules.map((item, index) => {
          const written = authored?.rules[index];
          return (
            <li key={index}>
              {isGroup(item) ? (
                <GroupExplanation group={item} authored={isGroup(written) ? written : undefined} />
              ) : (
                <RuleExplanation rule={item} authored={written && !isGroup(written) ? written : undefined} />
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function RuleExplanation({ rule, authored }: { rule: ExplainedRule; authored?: Rule }) {
  const op = OPERATORS.find((o) => o.value === rule.op)?.label ?? rule.op;
  const source = prettyTemplate(authored?.left ?? "");
  const field = source ? fieldLabel(source.split(".").at(-1) ?? source) : "Value";
  const missing = rule.left === null || rule.left === undefined;
  return (
    <div
      className={classNames(
        "grid gap-x-4 gap-y-1 rounded-md px-2.5 py-2 text-sm sm:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)_minmax(0,1fr)_auto] sm:items-center",
        rule.result === null ? "bg-subtle text-fg-3" : "bg-subtle",
      )}
    >
      <div className="min-w-0">
        <p className="truncate font-medium text-fg" title={source || undefined}>
          {field}
        </p>
        <p className="text-xs text-fg-3">{op}</p>
      </div>
      <Detail label="Expected">{rule.op === "is_empty" ? "Empty" : formatValue(rule.right)}</Detail>
      <Detail label="Received">
        {missing ? <span className="text-amber-700">No value in this run</span> : formatValue(rule.left)}
      </Detail>
      <Outcome value={rule.result} />
    </div>
  );
}

function Detail({ label, children }: { label: string; children: ReactNode }) {
  return (
    <p className="min-w-0 break-words">
      <span className="text-xs text-fg-3">{label} </span>
      <span className="text-fg tabular-nums">{children}</span>
    </p>
  );
}

function Outcome({ value }: { value: boolean | null }) {
  if (value === null)
    return <span className="inline-flex items-center gap-1 text-xs whitespace-nowrap text-fg-3">Not evaluated</span>;
  return value ? (
    <span className="inline-flex items-center gap-1 text-xs font-medium whitespace-nowrap text-emerald-700">
      <CheckIcon className="size-3.5" /> True
    </span>
  ) : (
    <span className="inline-flex items-center gap-1 text-xs font-medium whitespace-nowrap text-red-700">
      <CloseIcon className="size-3.5" /> False
    </span>
  );
}

/** The decision and submitted values of a finished task step, without opening the JSON. */
function TaskDecision({ step }: { step: RunStep }) {
  const output = record(step.output);
  const fields = Object.entries(record(output.fields));
  if (step.status !== "success" || fields.length === 0) return null;
  return (
    <dl className="mt-1.5 grid gap-x-4 gap-y-1 rounded-md border border-line bg-subtle px-2.5 py-1.5 text-xs sm:grid-cols-2">
      {fields.slice(0, 8).map(([name, value]) => (
        <div key={name} className="flex min-w-0 gap-1.5">
          <dt className="shrink-0 text-fg-3" title={name}>
            {fieldLabel(name)}:
          </dt>
          <dd className="truncate text-fg-2">{formatValue(value)}</dd>
        </div>
      ))}
    </dl>
  );
}

/** The destination without credentials or query values, which may carry tokens. */
function redactUrl(raw: string): string {
  try {
    const url = new URL(raw);
    url.username = "";
    url.password = "";
    for (const key of [...url.searchParams.keys()]) url.searchParams.set(key, "•••");
    return decodeURI(url.toString());
  } catch {
    return raw.split("?")[0] ?? raw;
  }
}

/** The request a webhook step sent and what came back, without opening the JSON. */
function WebhookCall({ step }: { step: RunStep }) {
  const input = record(step.input);
  const output = record(step.output);
  const status = output.status_code;
  const body = output.body;
  const ok = typeof status === "number" && status >= 200 && status < 300;
  const preview = body == null ? null : typeof body === "string" ? body : JSON.stringify(body);
  return (
    <div className="mt-1.5 space-y-1 rounded-md border border-line bg-subtle px-2.5 py-1.5 text-xs">
      <p className="flex flex-wrap items-center gap-x-2 gap-y-1">
        {typeof status === "number" ? (
          <Badge tone={ok ? "green" : "red"}>HTTP {status}</Badge>
        ) : (
          <Badge tone="red">No response</Badge>
        )}
        <span className="font-mono text-fg-2">{String(input.method ?? "")}</span>
        <span className="min-w-0 break-all font-mono text-fg-3">{redactUrl(String(input.url ?? ""))}</span>
        {step.attempts > 1 && <Badge tone="amber">{step.attempts - 1} retr{step.attempts === 2 ? "y" : "ies"}</Badge>}
      </p>
      {!ok && step.error && (
        <p className="text-red-700">Reason: {String(record(step.error).message ?? record(step.error).code ?? "unknown")}</p>
      )}
      {preview && (
        <p className="line-clamp-2 break-all font-mono text-fg-3" title={preview.slice(0, 2000)}>
          {preview}
        </p>
      )}
    </div>
  );
}
