import { useId, useRef, useState, type FormEvent } from "react";

import type { ApiError } from "../../api/client";
import type { Graph, Version } from "../../api/types";
import { Alert, Button, ButtonLink, ErrorAlert, Modal, StatusBadge, Textarea } from "../../components/ui";
import { knownPayloadFields } from "../builder/graph";
import { useRun, useStartRun, useVersions, useWorkflow } from "./api";

type Payload = Record<string, unknown>;

function parsePayload(text: string): { payload?: Payload; problem?: string } {
  if (!text.trim()) return { payload: {} };
  try {
    const value: unknown = JSON.parse(text);
    if (value === null || typeof value !== "object" || Array.isArray(value)) {
      return { problem: "The request data must be a JSON object, for example {\"amount\": 120}." };
    }
    return { payload: value as Payload };
  } catch (error) {
    return { problem: `Not valid JSON: ${(error as Error).message}` };
  }
}

function newKey(): string {
  return typeof crypto.randomUUID === "function"
    ? `manual-${crypto.randomUUID()}`
    : `manual-${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;
}

/** Every draft value equals the live one. Positions are ignored: layout never changes a run. */
function sameAsLive(draft: Graph | undefined, live: Graph): boolean {
  if (!draft) return true;
  const covers = (wanted: unknown, actual: unknown): boolean => {
    if (wanted === actual) return true;
    if (typeof wanted !== "object" || wanted === null || typeof actual !== "object" || actual === null) return false;
    if (Array.isArray(wanted) !== Array.isArray(actual)) return false;
    if (Array.isArray(wanted)) {
      const list = actual as unknown[];
      return wanted.length === list.length && wanted.every((item, i) => covers(item, list[i]));
    }
    // The published graph is read back with defaults filled in, so only the draft's keys count.
    return Object.entries(wanted).every(([key, value]) => covers(value, (actual as Payload)[key]));
  };
  const nodes = (graph: Graph) =>
    Object.fromEntries((graph.nodes ?? []).map((node) => [node.id, { ...node, position: undefined }]));
  const edges = (graph: Graph) =>
    (graph.edges ?? []).map((e) => `${e.source}:${e.handle}>${e.target}`).sort().join("|");
  const draftNodes = nodes(draft);
  const liveNodes = nodes(live);
  return (
    Object.keys(draftNodes).length === Object.keys(liveNodes).length &&
    Object.entries(draftNodes).every(([id, node]) => covers(node, liveNodes[id])) &&
    edges(draft) === edges(live)
  );
}

function samplePayload(live: Version | undefined): string {
  if (!live) return "{}";
  const sample: Payload = {};
  for (const path of knownPayloadFields(live.graph.nodes ?? [])) {
    let target = sample;
    const parts = path.split(".");
    parts.forEach((part, i) => {
      if (i === parts.length - 1) {
        if (!(part in target)) target[part] = "";
      } else {
        if (typeof target[part] !== "object" || target[part] === null) target[part] = {};
        target = target[part] as Payload;
      }
    });
  }
  return JSON.stringify(sample, null, 2);
}

/**
 * Starts the published version from the app. The request goes through the same checks,
 * rate limit and queue as an external HTTP trigger; the draft never runs.
 */
export function RunWorkflowDialog({
  workflowId,
  unsavedChanges = false,
  onClose,
}: {
  workflowId: string;
  /** The builder has edits that are not even saved yet. */
  unsavedChanges?: boolean;
  onClose: () => void;
}) {
  const workflow = useWorkflow(workflowId);
  const versions = useVersions(workflowId);
  const live = versions.data?.find((v) => v.is_live);
  const start = useStartRun(workflowId);
  const [text, setText] = useState<string | null>(null);
  const [runId, setRunId] = useState<string | null>(null);
  // One key per intentional submission: kept while the same data is retried after a failure.
  const submission = useRef<{ body: string; key: string } | null>(null);
  const textId = useId();

  const shown = text ?? samplePayload(live);
  const parsed = parsePayload(shown);
  const draftChanged =
    unsavedChanges || (live !== undefined && !sameAsLive(workflow.data?.draft_graph as Graph | undefined, live.graph));
  const liveNo = workflow.data?.live_version_no;
  const ready = workflow.data?.status === "active" && liveNo != null;

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!parsed.payload || start.isPending || !ready) return;
    const body = JSON.stringify(parsed.payload);
    if (submission.current?.body !== body) submission.current = { body, key: newKey() };
    start.mutate(
      { payload: parsed.payload, key: submission.current.key },
      {
        onSuccess: (started) => {
          submission.current = null;
          setRunId(started.run_id);
        },
      },
    );
  };

  return (
    <Modal
      open
      wide
      title={`Run ${workflow.data?.name ?? "workflow"}`}
      onClose={onClose}
      footer={
        runId ? (
          <>
            <Button
              onClick={() => {
                setRunId(null);
                start.reset();
              }}
            >
              Run again
            </Button>
            <ButtonLink variant="primary" to={`/runs/${runId}`}>
              View run details
            </ButtonLink>
          </>
        ) : (
          <>
            <Button onClick={onClose}>Cancel</Button>
            <Button
              type="submit"
              form="run-workflow-form"
              variant="primary"
              loading={start.isPending}
              disabled={!ready || !parsed.payload}
            >
              Run workflow
            </Button>
          </>
        )
      }
    >
      {runId ? (
        <RunProgress runId={runId} />
      ) : workflow.isPending || versions.isPending ? (
        <p className="text-sm text-fg-3">Loading…</p>
      ) : !ready ? (
        <Alert tone="amber">
          {workflow.data?.status === "archived"
            ? "This workflow is archived, so it cannot run."
            : "This workflow has no published version yet. Publish it before running it."}
        </Alert>
      ) : (
        <form id="run-workflow-form" onSubmit={submit} className="space-y-4">
          <p className="text-sm text-fg-2">
            Runs <strong className="font-medium text-fg">published version v{liveNo}</strong>,
            exactly as an HTTP request to its start URL would.
          </p>
          {draftChanged && (
            <Alert tone="amber">
              This workflow has {unsavedChanges ? "unsaved" : "unpublished"} changes. They are not used: the run uses
              version v{liveNo}. Publish first to run your latest changes.
            </Alert>
          )}
          <Alert tone="accent">
            Running is real. Webhook steps send requests to their external services and task steps assign work to
            people.
          </Alert>
          <div className="space-y-1.5">
            <label htmlFor={textId} className="block text-xs font-medium text-fg-2">
              Request data (JSON)
            </label>
            <Textarea
              id={textId}
              rows={9}
              spellCheck={false}
              className="font-mono text-xs leading-5"
              value={shown}
              invalid={!!parsed.problem}
              aria-invalid={!!parsed.problem}
              aria-describedby={`${textId}-hint`}
              onChange={(e) => setText(e.target.value)}
            />
            <p id={`${textId}-hint`} className={parsed.problem ? "text-xs text-red-600" : "text-xs text-fg-3"}>
              {parsed.problem ??
                "Available to steps as trigger.payload. Fields this workflow uses are filled in with empty values."}
            </p>
          </div>
          <StartError error={start.error} />
        </form>
      )}
    </Modal>
  );
}

function StartError({ error }: { error: ApiError | null }) {
  if (!error) return null;
  if (error.code === "rate_limited") {
    return <Alert>{error.message}. Wait a minute and run it again.</Alert>;
  }
  if (error.code === "idempotency_conflict") {
    return <Alert>This submission was already used with different data. Run it again to start a new run.</Alert>;
  }
  return <ErrorAlert error={error} />;
}

const PROGRESS: Record<string, string> = {
  queued: "Queued. A worker will pick it up in a moment.",
  running: "Running…",
  paused: "Paused at a human task. The run continues once the assignee completes or rejects the task.",
  success: "Finished successfully.",
  failed: "The run failed. Open the run details to see which step stopped it.",
};

function RunProgress({ runId }: { runId: string }) {
  const run = useRun(runId);
  const status = run.data?.status ?? "queued";
  return (
    <div className="space-y-3" role="status" aria-live="polite">
      <Alert tone={status === "failed" ? "red" : status === "success" ? "green" : status === "paused" ? "amber" : "accent"}>
        <span className="font-medium">Run started.</span> {PROGRESS[status]}
      </Alert>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-sm">
        <dt className="text-fg-3">Status</dt>
        <dd>
          <StatusBadge status={status} />
        </dd>
        <dt className="text-fg-3">Version</dt>
        <dd className="text-fg">{run.data ? `v${run.data.version_no}` : "…"}</dd>
        <dt className="text-fg-3">Run id</dt>
        <dd className="break-all font-mono text-xs text-fg-2">{runId}</dd>
      </dl>
    </div>
  );
}
