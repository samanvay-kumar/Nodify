import { useRef, useState, type CSSProperties, type KeyboardEvent, type PointerEvent, type ReactNode } from "react";
import { useNavigate, useSearchParams } from "react-router";

import type { AiMessage } from "../../api/types";
import { ArchitectIcon } from "../../components/icons";
import { Alert, Button, ConfirmDialog, LoadingState, Tabs } from "../../components/ui";
import { classNames, errorMessage } from "../../lib/utils";
import { NODE_META } from "../builder/graph";
import { NODE_ICONS } from "../builder/WorkflowNode";
import {
  useAcceptAiProposal,
  useAiSession,
  useAiStatus,
  useCreateAiSession,
  useDiscardAiSession,
  useSendAiMessage,
} from "./api";
import { COMPOSER_ID, Composer, MessageList } from "./Conversation";
import { ProposalPreview } from "./ProposalPreview";

const EXAMPLES = [
  {
    title: "Approval workflow",
    node: "task",
    prompt:
      "When a student requests a certificate, ask a reviewer to approve it. If it is approved, notify the registry system; if it is rejected, log the rejection.",
  },
  {
    title: "Conditional request routing",
    node: "condition",
    prompt:
      "Route incoming support tickets: fee tickets above an amount we agree on go to a finance review, and every other ticket is sent to programme support.",
  },
  {
    title: "Human review and webhooks",
    node: "webhook",
    prompt:
      "When a purchase request arrives, have a manager review it with the amount and supplier shown, then send approved requests to our procurement system by webhook.",
  },
] as const;

type Pane = "chat" | "preview";
type Phase = "working" | "clarify" | "ready" | "failed" | "accepted" | "describe";

const PHASES: Record<Phase, { label: string; dot: string }> = {
  working: { label: "Processing your request", dot: "bg-accent animate-pulse" },
  clarify: { label: "Waiting for clarification", dot: "bg-amber-500" },
  ready: { label: "Workflow ready for review", dot: "bg-accent" },
  failed: { label: "Unable to generate workflow", dot: "bg-red-500" },
  accepted: { label: "Proposal accepted", dot: "bg-accent" },
  describe: { label: "Describe your process", dot: "bg-fg-4" },
};

function phaseOf(busy: boolean, accepted: boolean, last: AiMessage | undefined, hasProposal: boolean): Phase {
  if (accepted) return "accepted";
  if (busy) return "working";
  if (last?.kind === "clarification") return "clarify";
  if (last?.kind === "invalid" || last?.kind === "unsupported") return "failed";
  return hasProposal ? "ready" : "describe";
}

function focusComposer() {
  // After a pane switch the composer is only focusable once it is visible again.
  requestAnimationFrame(() => {
    const el = document.getElementById(COMPOSER_ID) as HTMLTextAreaElement | null;
    el?.focus();
    el?.setSelectionRange(el.value.length, el.value.length);
  });
}

/**
 * AI Architect: describe a process, answer its questions, review the proposed workflow and accept
 * it as a draft. The conversation lives on the server, keyed by `?session=`, so a reload resumes it.
 */
export function AIArchitectPage() {
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const sessionId = params.get("session");
  const status = useAiStatus();
  const session = useAiSession(sessionId);
  const create = useCreateAiSession();
  const send = useSendAiMessage();
  const accept = useAcceptAiProposal();
  const discard = useDiscardAiSession();

  const [draft, setDraft] = useState("");
  const [pending, setPending] = useState<string | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const [pane, setPane] = useState<Pane>("chat");
  const [confirmDiscard, setConfirmDiscard] = useState(false);
  // Blocks a second submission (a double Enter) before React re-renders with the pending state.
  const inFlight = useRef(false);

  const messages = session.data?.messages ?? [];
  const proposal = session.data?.proposal;
  const accepted = session.data?.workflow_id ?? null;
  const unavailable = Boolean(status.data && !status.data.available);
  const busy = create.isPending || send.isPending || pending !== null;
  const lastAssistant = [...messages].reverse().find((m) => m.role === "assistant");

  async function submit(text: string) {
    const content = text.trim();
    if (!content || inFlight.current) return;
    inFlight.current = true;
    setPending(content);
    setFailed(null);
    setDraft("");
    try {
      const id = sessionId ?? (await create.mutateAsync()).id;
      if (!sessionId) setParams({ session: id }, { replace: true });
      const updated = await send.mutateAsync({ sessionId: id, content });
      if (updated.proposal && updated.messages.at(-1)?.kind === "proposal") setPane("preview");
    } catch {
      setFailed(content);
      setDraft(content);
    } finally {
      inFlight.current = false;
      setPending(null);
    }
  }

  function startOver() {
    const reset = () => {
      setConfirmDiscard(false);
      setParams({}, { replace: true });
      setDraft("");
      setFailed(null);
      setPane("chat");
      send.reset();
      accept.reset();
    };
    if (!sessionId) return reset();
    discard.mutate(sessionId, { onSuccess: reset });
  }

  function onAccept() {
    if (!sessionId) return;
    accept.mutate(sessionId, { onSuccess: (result) => navigate(`/workflows/${result.workflow_id}`) });
  }

  if (sessionId && session.isPending) return <LoadingState label="Loading conversation…" />;

  const notFound = Boolean(sessionId && session.isError);
  const started = Boolean(sessionId && !notFound && (messages.length > 0 || pending));
  const sendError = failed && <SendError error={send.error ?? create.error} onRetry={() => void submit(failed)} />;

  if (!started) {
    return (
      <Landing
        draft={draft}
        onDraft={setDraft}
        onSubmit={() => void submit(draft)}
        busy={busy}
        unavailable={unavailable}
        notFound={notFound}
        error={sendError}
      />
    );
  }

  const phase = PHASES[phaseOf(busy, Boolean(accepted), lastAssistant, Boolean(proposal))];

  const conversation = (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex h-12 shrink-0 items-center justify-between gap-2 border-b border-line px-4">
        <div className="flex min-w-0 items-center gap-3">
          <h1 className="flex shrink-0 items-center gap-2 text-sm font-semibold text-fg">
            <ArchitectIcon className="size-4 text-accent-fg" /> AI Architect
          </h1>
          <span role="status" className="flex min-w-0 items-center gap-1.5 text-xs text-fg-3">
            <span className={classNames("size-1.5 shrink-0 rounded-full", phase.dot)} aria-hidden />
            <span className="truncate">{phase.label}</span>
          </span>
        </div>
        <Button variant="ghost" size="sm" onClick={() => setConfirmDiscard(true)}>
          Start over
        </Button>
      </div>
      <MessageList
        messages={messages}
        pending={pending}
        answerable={!busy && !accepted && !unavailable}
        onAnswer={(text) => void submit(text)}
        onShowPreview={() => setPane("preview")}
      />
      <div className="shrink-0 space-y-2 px-3 pt-1 pb-3 sm:px-4">
        <div className="mx-auto max-w-[42rem] space-y-2">
          {sendError}
          <AvailabilityNotice unavailable={unavailable} />
          {accepted ? (
            <p className="rounded-lg border border-line bg-subtle px-3 py-2 text-xs text-fg-3">
              This workflow was saved as a draft. Start over to design another one.
            </p>
          ) : (
            <Composer
              value={draft}
              onChange={setDraft}
              onSubmit={() => void submit(draft)}
              busy={busy}
              disabled={unavailable}
              placeholder={proposal ? "Describe a change to the workflow…" : "Answer the questions or add details…"}
            />
          )}
        </div>
      </div>
    </div>
  );

  const preview = (
    <ProposalPreview
      proposal={proposal}
      workflowId={accepted}
      updating={busy}
      lastTurnFailed={lastAssistant?.kind === "invalid" && Boolean(proposal)}
      accepting={accept.isPending}
      acceptError={accept.error}
      onAccept={onAccept}
      onDiscard={() => setConfirmDiscard(true)}
      onRequestChanges={() => {
        setPane("chat");
        focusComposer();
      }}
    />
  );

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="shrink-0 border-b border-line bg-surface px-3 py-2 lg:hidden">
        <Tabs<Pane>
          value={pane}
          options={[
            { value: "chat", label: "Chat" },
            { value: "preview", label: proposal ? "Preview" : "Preview (waiting)" },
          ]}
          onChange={setPane}
        />
      </div>
      <SplitView
        pane={pane}
        first={
          <section aria-label="Conversation" className="h-full bg-surface">
            {conversation}
          </section>
        }
        second={
          <section aria-label="Workflow preview" className="h-full bg-canvas">
            {preview}
          </section>
        }
      />
      <ConfirmDialog
        open={confirmDiscard}
        title="Start over?"
        message={
          accepted
            ? "This clears the conversation. The draft you already saved stays in Workflows."
            : proposal
              ? "This discards the conversation and the current proposal. No workflow is created or changed."
              : "This discards the conversation. No workflow is created or changed."
        }
        confirmLabel="Discard and start over"
        danger
        loading={discard.isPending}
        error={discard.error}
        onConfirm={startOver}
        onClose={() => setConfirmDiscard(false)}
      />
    </div>
  );
}

// --- Landing -----------------------------------------------------------------------------

function Landing({
  draft,
  onDraft,
  onSubmit,
  busy,
  unavailable,
  notFound,
  error,
}: {
  draft: string;
  onDraft: (value: string) => void;
  onSubmit: () => void;
  busy: boolean;
  unavailable: boolean;
  notFound: boolean;
  error: ReactNode;
}) {
  return (
    <div className="relative isolate flex min-h-full items-center justify-center overflow-hidden px-4 py-10 sm:py-14">
      <div aria-hidden className="ambient-mint pointer-events-none absolute inset-0 -z-20" />
      <div aria-hidden className="canvas-grid pointer-events-none absolute inset-0 -z-10" />
      <div className="w-full max-w-[42rem]">
        <span className="mx-auto flex size-10 items-center justify-center rounded-xl border border-accent/30 bg-accent-soft text-accent-fg">
          <ArchitectIcon className="size-5" />
        </span>
        <h1 className="mt-5 text-center text-2xl font-semibold tracking-tight text-balance text-fg sm:text-[1.75rem]">
          What would you like to automate?
        </h1>
        <p className="mx-auto mt-2 max-w-md text-center text-[15px] text-pretty text-fg-3">
          Describe your process. AI Architect will help you turn it into a working workflow.
        </p>
        <div className="mt-7 space-y-3">
          {notFound && <Alert tone="amber">That conversation no longer exists. Start a new one below.</Alert>}
          <AvailabilityNotice unavailable={unavailable} />
          <Composer
            value={draft}
            onChange={onDraft}
            onSubmit={onSubmit}
            busy={busy}
            disabled={unavailable}
            large
            placeholder="For example: when a refund request arrives, ask finance to approve it…"
          />
          {error}
        </div>
        <ul
          aria-label="Example requests"
          className="mt-5 divide-y divide-line overflow-hidden rounded-lg border border-line bg-surface"
        >
          {EXAMPLES.map((example) => {
            const Icon = NODE_ICONS[example.node];
            return (
              <li key={example.title}>
                <button
                  type="button"
                  onClick={() => {
                    onDraft(example.prompt);
                    focusComposer();
                  }}
                  className="group flex w-full items-start gap-3 px-3.5 py-2.5 text-left transition-colors hover:bg-subtle focus-visible:-outline-offset-2"
                >
                  <span
                    className={classNames(
                      "mt-0.5 flex size-6 shrink-0 items-center justify-center rounded-md ring-1 ring-inset",
                      NODE_META[example.node].iconTone,
                    )}
                  >
                    <Icon className="size-3.5" />
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block text-sm font-medium text-fg">{example.title}</span>
                    <span className="mt-0.5 line-clamp-2 text-xs leading-relaxed text-fg-3 sm:line-clamp-1">
                      {example.prompt}
                    </span>
                  </span>
                  <span className="mt-0.5 hidden text-xs font-medium text-accent-fg opacity-0 transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100 sm:block">
                    Use
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
        <p className="mt-5 text-center text-xs text-pretty text-fg-4">
          AI Architect only uses this organisation&apos;s users and task forms. It never publishes or runs a workflow.
        </p>
      </div>
    </div>
  );
}

// --- Split view --------------------------------------------------------------------------

const SPLIT_KEY = "workflow-engine.ai-split";
const SPLIT_DEFAULT = 35;
const SPLIT_MIN = 28;
const SPLIT_MAX = 55;
const clampSplit = (value: number) => Math.min(SPLIT_MAX, Math.max(SPLIT_MIN, Math.round(value)));

/**
 * Conversation beside the preview on wide screens, resizable by dragging or with the arrow keys
 * (the width is remembered); one pane at a time below `lg`. Both panes stay mounted, so switching
 * tabs keeps the scroll position, the draft and the canvas.
 */
function SplitView({ pane, first, second }: { pane: Pane; first: ReactNode; second: ReactNode }) {
  const container = useRef<HTMLDivElement>(null);
  const [split, setSplit] = useState(() => clampSplit(Number(localStorage.getItem(SPLIT_KEY)) || SPLIT_DEFAULT));
  const [dragging, setDragging] = useState(false);

  const save = (value: number) => {
    const next = clampSplit(value);
    setSplit(next);
    localStorage.setItem(SPLIT_KEY, String(next));
  };
  const onPointerMove = (event: PointerEvent) => {
    if (!dragging || !container.current) return;
    const box = container.current.getBoundingClientRect();
    save(((event.clientX - box.left) / box.width) * 100);
  };
  const onKeyDown = (event: KeyboardEvent) => {
    const steps: Record<string, number> = { ArrowLeft: -2, ArrowRight: 2, Home: SPLIT_MIN - split, End: SPLIT_MAX - split };
    const step = steps[event.key];
    if (step === undefined) return;
    event.preventDefault();
    save(split + step);
  };

  return (
    <div
      ref={container}
      className={classNames("flex min-h-0 flex-1", dragging && "cursor-col-resize select-none")}
      onPointerMove={onPointerMove}
      onPointerUp={() => setDragging(false)}
      onPointerCancel={() => setDragging(false)}
      style={{ "--split": `${split}%` } as CSSProperties}
    >
      <div
        className={classNames(
          "min-h-0 w-full min-w-0 lg:block lg:w-[var(--split)] lg:max-w-[52rem] lg:min-w-[22rem] lg:shrink-0",
          pane === "chat" ? "block" : "hidden",
        )}
      >
        {first}
      </div>
      <div
        role="separator"
        aria-orientation="vertical"
        aria-label="Resize conversation"
        aria-valuemin={SPLIT_MIN}
        aria-valuemax={SPLIT_MAX}
        aria-valuenow={split}
        tabIndex={0}
        onKeyDown={onKeyDown}
        onPointerDown={(event) => {
          event.currentTarget.setPointerCapture(event.pointerId);
          setDragging(true);
        }}
        onDoubleClick={() => save(SPLIT_DEFAULT)}
        title="Drag to resize, double-click to reset"
        className="group relative z-10 hidden w-px shrink-0 cursor-col-resize bg-line outline-none lg:block"
      >
        <span
          aria-hidden
          className={classNames(
            "absolute inset-y-0 -left-1 w-[9px] transition-colors group-hover:bg-accent/25 group-focus-visible:bg-accent/40",
            dragging && "bg-accent/40",
          )}
        />
      </div>
      <div className={classNames("min-h-0 min-w-0 flex-1 lg:block", pane === "preview" ? "block" : "hidden")}>
        {second}
      </div>
    </div>
  );
}

// --- Notices -----------------------------------------------------------------------------

function AvailabilityNotice({ unavailable }: { unavailable: boolean }) {
  if (!unavailable) return null;
  return (
    <Alert tone="amber">
      AI Architect is unavailable: no AI provider is configured on the server. You can still build workflows by hand
      in Workflows.
    </Alert>
  );
}

function SendError({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  return (
    <div
      className="flex items-center justify-between gap-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800"
      role="alert"
    >
      <span className="min-w-0">
        {errorMessage(error) || "The message could not be sent."} Your message was not saved.
      </span>
      <Button size="sm" onClick={onRetry}>
        Retry
      </Button>
    </div>
  );
}
