// The AI Architect conversation: message list, clarification answers and the composer.
import {
  Fragment,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
  type ReactNode,
} from "react";

import type { AiMessage, AiQuestion } from "../../api/types";
import { AlertIcon, ArchitectIcon, ArrowDownIcon, SendIcon } from "../../components/icons";
import { Button, Spinner } from "../../components/ui";
import { classNames } from "../../lib/utils";

const clock = new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit" });
const full = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });

// --- Rich text ---------------------------------------------------------------------------

/**
 * Paragraphs, bulleted or numbered lists, **bold**, *emphasis* and `code` from model text, built as
 * React elements. Model output is never inserted as HTML.
 */
export function RichText({ text }: { text: string }) {
  const blocks = text.trim().split(/\n{2,}/);
  return (
    <div className="space-y-2">
      {blocks.map((block, index) => {
        const lines = block.split("\n");
        const bullet = lines.every((line) => /^\s*[-*•]\s+/.test(line));
        const numbered = lines.every((line) => /^\s*\d+[.)]\s+/.test(line));
        if (bullet || numbered) {
          const List = numbered ? "ol" : "ul";
          return (
            <List key={index} className={classNames("space-y-1 pl-5", numbered ? "list-decimal" : "list-disc")}>
              {lines.map((line, i) => (
                <li key={i} className="pl-0.5 marker:text-fg-4">
                  {inline(line.replace(/^\s*(?:[-*•]|\d+[.)])\s+/, ""))}
                </li>
              ))}
            </List>
          );
        }
        return (
          <p key={index} className="text-pretty">
            {lines.map((line, i) => (
              <Fragment key={i}>
                {i > 0 && <br />}
                {inline(line)}
              </Fragment>
            ))}
          </p>
        );
      })}
    </div>
  );
}

function inline(text: string): ReactNode[] {
  return text.split(/(\*\*[^*]+\*\*|`[^`]+`|\*[^*\s][^*]*\*|_[^_\s][^_]*_)/g).map((part, i) => {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4)
      return <strong key={i} className="font-semibold text-fg">{part.slice(2, -2)}</strong>;
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2)
      return <code key={i} className="rounded bg-muted px-1 py-px font-mono text-[0.85em]">{part.slice(1, -1)}</code>;
    if (/^([*_]).+\1$/.test(part)) return <em key={i}>{part.slice(1, -1)}</em>;
    return part;
  });
}

// --- Message list ------------------------------------------------------------------------

/**
 * Follows new messages while the reader is at the bottom. Once they scroll up to reread, their
 * position is kept and a "Latest" button brings them back.
 */
export function MessageList({
  messages,
  pending,
  answerable,
  onAnswer,
  onShowPreview,
}: {
  messages: AiMessage[];
  pending: string | null;
  /** The latest clarification can be answered with controls; false while sending or after acceptance. */
  answerable: boolean;
  onAnswer: (text: string) => void;
  onShowPreview: () => void;
}) {
  const scroller = useRef<HTMLDivElement>(null);
  const pinned = useRef(true);
  const [away, setAway] = useState(false);

  const toBottom = (smooth: boolean) => {
    const el = scroller.current;
    if (!el) return;
    const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
    el.scrollTo({ top: el.scrollHeight, behavior: smooth && !reduce ? "smooth" : "auto" });
  };

  useLayoutEffect(() => toBottom(false), []);
  useEffect(() => {
    // Sending always returns to the latest message; replies only follow a reader already there.
    if (pending) pinned.current = true;
    if (pinned.current) toBottom(true);
  }, [messages.length, pending]);

  const onScroll = () => {
    const el = scroller.current;
    if (!el) return;
    const atBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 72;
    pinned.current = atBottom;
    setAway(!atBottom);
  };

  const last = messages.at(-1);
  return (
    <div className="relative min-h-0 flex-1">
      <div
        ref={scroller}
        onScroll={onScroll}
        className="h-full overflow-y-auto overscroll-contain px-4 py-5 sm:px-5"
        role="log"
        aria-label="Conversation with AI Architect"
        aria-live="polite"
        aria-busy={Boolean(pending)}
      >
        <div className="mx-auto max-w-[42rem] space-y-6">
          {messages.map((message) =>
            message.role === "user" ? (
              <UserMessage key={message.id} text={message.content} at={message.created_at} />
            ) : (
              <AssistantMessage
                key={message.id}
                message={message}
                answerable={answerable && message === last}
                onAnswer={onAnswer}
                onShowPreview={onShowPreview}
              />
            ),
          )}
          {pending && (
            <>
              <UserMessage text={pending} />
              <Working />
            </>
          )}
        </div>
      </div>
      {away && (
        <button
          type="button"
          onClick={() => toBottom(true)}
          className="glass absolute bottom-3 left-1/2 flex -translate-x-1/2 items-center gap-1.5 rounded-full px-3 py-1.5 text-xs font-medium text-fg-2 hover:text-fg"
        >
          <ArrowDownIcon className="size-3.5" /> Latest
        </button>
      )}
    </div>
  );
}

function Stamp({ at }: { at?: string }) {
  if (!at) return null;
  const date = new Date(at);
  return (
    <time dateTime={at} title={full.format(date)} className="text-[11px] text-fg-4 tabular-nums">
      {clock.format(date)}
    </time>
  );
}

function UserMessage({ text, at }: { text: string; at?: string }) {
  return (
    <div className="flex flex-col items-end gap-1">
      <p className="max-w-[88%] rounded-xl rounded-br-sm border border-line bg-subtle px-3.5 py-2 text-sm leading-relaxed break-words whitespace-pre-wrap text-fg">
        {text}
      </p>
      <Stamp at={at} />
    </div>
  );
}

function AssistantMark() {
  return (
    <span className="mt-px flex size-6 shrink-0 items-center justify-center rounded-md bg-accent-soft text-accent-fg">
      <ArchitectIcon className="size-3.5" />
    </span>
  );
}

function Working() {
  return (
    <div className="flex items-center gap-3" role="status">
      <AssistantMark />
      <span className="flex items-center gap-2 text-sm text-fg-3">
        Processing your request
        <span className="working-dots flex gap-0.5" aria-hidden>
          <span className="size-1 rounded-full bg-accent" />
          <span className="size-1 rounded-full bg-accent" />
          <span className="size-1 rounded-full bg-accent" />
        </span>
      </span>
    </div>
  );
}

function AssistantMessage({
  message,
  answerable,
  onAnswer,
  onShowPreview,
}: {
  message: AiMessage;
  answerable: boolean;
  onAnswer: (text: string) => void;
  onShowPreview: () => void;
}) {
  const questions = message.questions ?? [];
  const problem = message.kind === "invalid" || message.kind === "unsupported";
  return (
    <div className="flex gap-3">
      <AssistantMark />
      <div className="min-w-0 flex-1 space-y-3 text-sm leading-relaxed break-words text-fg">
        {problem ? (
          <div className="flex gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-amber-900">
            <AlertIcon className="mt-0.5 size-4 shrink-0" />
            <div className="min-w-0 space-y-1">
              <RichText text={message.content} />
              {message.kind === "unsupported" && (
                <p className="text-xs opacity-80">Nodify cannot do this. Try the alternative suggested, or rephrase.</p>
              )}
              {/* The conversation already holds the request, so a retry needs no retyping. */}
              {message.kind === "invalid" && answerable && (
                <Button size="sm" variant="secondary" className="mt-1.5" onClick={() => onAnswer("Please try again.")}>
                  Try again
                </Button>
              )}
            </div>
          </div>
        ) : (
          <RichText text={message.content} />
        )}
        {questions.length > 0 &&
          (answerable ? (
            <ClarificationForm questions={questions} onSubmit={onAnswer} />
          ) : (
            <ul className="space-y-1.5 border-l-2 border-line pl-3 text-fg-2">
              {questions.map((question) => (
                <li key={question.field + question.question}>{question.question}</li>
              ))}
            </ul>
          ))}
        {message.kind === "proposal" && (
          <button
            type="button"
            onClick={onShowPreview}
            className="inline-flex items-center gap-1.5 rounded-md border border-accent/30 bg-accent-soft px-2.5 py-1 text-xs font-medium text-accent-fg hover:border-accent/60 lg:hidden"
          >
            <ArchitectIcon className="size-3.5" /> View the workflow
          </button>
        )}
        <Stamp at={message.created_at} />
      </div>
    </div>
  );
}

// --- Clarifications ----------------------------------------------------------------------

const OTHER = "\u0000other";
const MANY_OPTIONS = 6;

/**
 * Answers the assistant's questions with the options the server sent (only those; nothing is
 * invented), or free text. All answers go back as one message; unanswered questions are skipped,
 * and the composer below still accepts a reply in plain language.
 */
function ClarificationForm({ questions, onSubmit }: { questions: AiQuestion[]; onSubmit: (text: string) => void }) {
  const [choice, setChoice] = useState<Record<number, string>>({});
  const [typed, setTyped] = useState<Record<number, string>>({});

  const answerOf = (index: number) => {
    const picked = choice[index];
    return (picked && picked !== OTHER ? picked : (typed[index] ?? "")).trim();
  };
  const answered = questions.filter((_, i) => answerOf(i)).length;

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!answered) return;
    onSubmit(
      questions
        .map((question, i) => (answerOf(i) ? `${question.question} ${answerOf(i)}` : null))
        .filter(Boolean)
        .join("\n"),
    );
  }

  return (
    <form onSubmit={submit} className="overflow-hidden rounded-lg border border-line bg-surface">
      <div className="divide-y divide-line">
        {questions.map((question, index) => (
          <QuestionField
            key={question.field + question.question}
            question={question}
            choice={choice[index] ?? ""}
            typed={typed[index] ?? ""}
            onChoice={(value) => setChoice({ ...choice, [index]: value })}
            onTyped={(value) => setTyped({ ...typed, [index]: value })}
          />
        ))}
      </div>
      <div className="flex items-center justify-between gap-3 border-t border-line bg-subtle px-3 py-2">
        <span className="text-xs text-fg-3 tabular-nums">
          {answered} of {questions.length} answered
        </span>
        <Button type="submit" size="sm" variant="primary" disabled={!answered} icon={<SendIcon className="size-3.5" />}>
          Send {answered > 1 ? "answers" : "answer"}
        </Button>
      </div>
    </form>
  );
}

function QuestionField({
  question,
  choice,
  typed,
  onChoice,
  onTyped,
}: {
  question: AiQuestion;
  choice: string;
  typed: string;
  onChoice: (value: string) => void;
  onTyped: (value: string) => void;
}) {
  const id = useId();
  const options = question.options ?? [];
  const wantsUrl = /url|webhook|endpoint|destination/i.test(`${question.field} ${question.question}`);
  const textInput = (label: string, placeholder: string) => (
    <input
      aria-label={label}
      name={`answer-${question.field}`}
      autoComplete="off"
      spellCheck={!wantsUrl}
      value={typed}
      onChange={(event) => onTyped(event.target.value)}
      inputMode={wantsUrl ? "url" : "text"}
      placeholder={placeholder}
      className="block w-full rounded-md border border-line-strong bg-surface px-2.5 py-1.5 text-sm text-fg placeholder:text-fg-4 focus:border-accent focus:ring-3 focus:ring-accent/20 focus:outline-none"
    />
  );

  return (
    <div role="group" aria-labelledby={`${id}-q`} className="px-3 py-3">
      <p id={`${id}-q`} className="mb-2 text-sm font-medium text-fg">
        {question.question}
      </p>
      {options.length === 0 && textInput(question.question, wantsUrl ? "https://" : "Type your answer")}
      {options.length > MANY_OPTIONS && (
        <>
          <select
            aria-label={question.question}
            value={choice}
            onChange={(event) => onChoice(event.target.value)}
            className="block w-full rounded-md border border-line-strong bg-surface px-2.5 py-1.5 text-sm text-fg focus:border-accent focus:ring-3 focus:ring-accent/20 focus:outline-none"
          >
            <option value="">Choose…</option>
            {options.map((option) => (
              <option key={option} value={option}>
                {option}
              </option>
            ))}
            <option value={OTHER}>Something else…</option>
          </select>
          {choice === OTHER && <div className="mt-2">{textInput(`${question.question} (your answer)`, "Type your answer")}</div>}
        </>
      )}
      {options.length > 0 && options.length <= MANY_OPTIONS && (
        <>
          <div className="flex flex-wrap gap-1.5">
            {[...options, OTHER].map((option) => (
              <label
                key={option}
                className={classNames(
                  "relative cursor-pointer rounded-md border px-2.5 py-1 text-xs transition-colors has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-accent",
                  choice === option
                    ? "border-accent bg-accent-soft font-medium text-accent-fg"
                    : "border-line-strong text-fg-2 hover:border-fg-4 hover:text-fg",
                )}
              >
                <input
                  type="radio"
                  name={id}
                  value={option}
                  checked={choice === option}
                  onChange={() => onChoice(option)}
                  className="sr-only"
                />
                {option === OTHER ? "Something else" : option}
              </label>
            ))}
          </div>
          {choice === OTHER && <div className="mt-2">{textInput(`${question.question} (your answer)`, "Type your answer")}</div>}
        </>
      )}
    </div>
  );
}

// --- Composer ----------------------------------------------------------------------------

export const COMPOSER_ID = "ai-composer";
const MAX_HEIGHT = 240;

/** Enter sends and Shift+Enter adds a line; the box grows with its text up to a limit. */
export function Composer({
  value,
  onChange,
  onSubmit,
  busy,
  disabled,
  placeholder,
  large = false,
}: {
  value: string;
  onChange: (value: string) => void;
  onSubmit: () => void;
  busy: boolean;
  disabled: boolean;
  placeholder: string;
  large?: boolean;
}) {
  const area = useRef<HTMLTextAreaElement>(null);
  useLayoutEffect(() => {
    const el = area.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, MAX_HEIGHT)}px`;
  }, [value]);

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      onSubmit();
    }
  }
  function handleSubmit(event: FormEvent) {
    event.preventDefault();
    onSubmit();
  }
  const empty = !value.trim();
  return (
    <form
      onSubmit={handleSubmit}
      aria-busy={busy}
      className={classNames(
        "glass rounded-xl transition-[border-color,box-shadow] duration-150 focus-within:border-accent/70 focus-within:ring-3 focus-within:ring-accent/15",
        large ? "p-2.5" : "p-2",
      )}
    >
      <label className="sr-only" htmlFor={COMPOSER_ID}>
        Message AI Architect
      </label>
      <textarea
        ref={area}
        id={COMPOSER_ID}
        name="message"
        autoComplete="off"
        value={value}
        onChange={(event) => onChange(event.target.value)}
        onKeyDown={onKeyDown}
        disabled={disabled}
        maxLength={4000}
        rows={large ? 3 : 1}
        placeholder={placeholder}
        style={{ maxHeight: MAX_HEIGHT }}
        className={classNames(
          "block w-full resize-none bg-transparent px-2 py-1.5 text-fg placeholder:text-fg-4 focus:outline-none disabled:cursor-not-allowed",
          large ? "min-h-[5.5rem] text-[15px] leading-relaxed" : "text-sm leading-relaxed",
        )}
      />
      <div className="flex items-center justify-between gap-3 pl-2">
        <span className="text-[11px] text-fg-4">
          {busy ? "Waiting for the reply…" : "Enter to send, Shift+Enter for a new line"}
        </span>
        <button
          type="submit"
          disabled={disabled || busy || empty}
          aria-label="Send message"
          title={empty ? "Type a message to send" : "Send"}
          className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-accent text-on-accent transition-colors hover:bg-accent-hover disabled:cursor-not-allowed disabled:bg-muted disabled:text-fg-4"
        >
          {busy ? <Spinner className="size-4" /> : <SendIcon className="size-4" />}
        </button>
      </div>
    </form>
  );
}
