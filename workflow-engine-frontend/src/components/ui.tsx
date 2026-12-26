// Shared presentational building blocks. Each component renders only; data comes in as props.
import {
  useEffect,
  useId,
  useRef,
  useState,
  type ButtonHTMLAttributes,
  type ComponentProps,
  type ReactNode,
} from "react";

import { Link } from "react-router";

import { classNames, errorMessage } from "../lib/utils";
import { AlertIcon, CheckIcon, ChevronRightIcon, CloseIcon, CopyIcon, InboxIcon, MoreIcon, SearchIcon } from "./icons";

// --- Buttons -----------------------------------------------------------------------------

type ButtonVariant = "primary" | "secondary" | "ghost" | "danger" | "success";

const BUTTON_VARIANTS: Record<ButtonVariant, string> = {
  primary: "bg-accent text-on-accent shadow-xs hover:bg-accent-hover disabled:opacity-45",
  secondary:
    "border border-line-strong bg-surface text-fg shadow-xs hover:border-fg-4/60 hover:bg-subtle disabled:text-fg-4",
  ghost: "text-fg-2 hover:bg-muted hover:text-fg disabled:text-fg-4",
  danger: "bg-danger text-on-danger shadow-xs hover:bg-danger-hover disabled:opacity-45",
  success: "bg-emerald-600 text-white shadow-sm hover:bg-emerald-700 disabled:opacity-50 dark:text-gray-950",
};

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: "sm" | "md";
  loading?: boolean;
  icon?: ReactNode;
}

export function Button({
  variant = "secondary",
  size = "md",
  loading = false,
  icon,
  className,
  children,
  disabled,
  type = "button",
  ...rest
}: ButtonProps) {
  return (
    <button
      type={type}
      disabled={disabled || loading}
      className={classNames(
        "inline-flex items-center justify-center gap-1.5 rounded-md font-medium whitespace-nowrap transition-[background-color,border-color,color,opacity] duration-150 active:translate-y-px disabled:cursor-not-allowed disabled:active:translate-y-0",
        size === "sm" ? "h-8 px-2.5 text-xs" : "h-9 px-3.5 text-sm",
        BUTTON_VARIANTS[variant],
        className,
      )}
      {...rest}
    >
      {loading ? <Spinner className="size-3.5" /> : icon}
      {children}
    </button>
  );
}

/** A navigation link styled as a button. */
export function ButtonLink({
  to,
  variant = "secondary",
  size = "md",
  icon,
  children,
  className,
  ...rest
}: {
  to: string;
  variant?: ButtonVariant;
  size?: "sm" | "md";
  icon?: ReactNode;
  children: ReactNode;
  className?: string;
  "aria-label"?: string;
}) {
  return (
    <Link
      to={to}
      className={classNames(
        "inline-flex items-center justify-center gap-1.5 rounded-md font-medium whitespace-nowrap transition-colors",
        size === "sm" ? "h-8 px-2.5 text-xs" : "h-9 px-3.5 text-sm",
        BUTTON_VARIANTS[variant],
        className,
      )}
      {...rest}
    >
      {icon}
      {children}
    </Link>
  );
}

export function CopyButton({ value, label = "Copy" }: { value: string; label?: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <Button
      size="sm"
      variant="secondary"
      icon={copied ? <CheckIcon className="size-3.5" /> : <CopyIcon className="size-3.5" />}
      onClick={() => {
        void navigator.clipboard.writeText(value).then(() => {
          setCopied(true);
          setTimeout(() => setCopied(false), 1500);
        });
      }}
    >
      {copied ? "Copied" : label}
    </Button>
  );
}

// --- Status ------------------------------------------------------------------------------

type Tone = "gray" | "accent" | "green" | "amber" | "red" | "blue" | "purple";

const TONES: Record<Tone, string> = {
  gray: "bg-muted text-fg-2 ring-line",
  accent: "bg-accent-soft text-accent-fg ring-accent/25",
  green: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  amber: "bg-amber-50 text-amber-800 ring-amber-200",
  red: "bg-red-50 text-red-700 ring-red-200",
  blue: "bg-sky-50 text-sky-700 ring-sky-200",
  purple: "bg-violet-50 text-violet-700 ring-violet-200",
};

export function Badge({ tone = "gray", children }: { tone?: Tone; children: ReactNode }) {
  return (
    <span
      className={classNames(
        "inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium whitespace-nowrap ring-1 ring-inset",
        TONES[tone],
      )}
    >
      {children}
    </span>
  );
}

const DOTS: Record<Tone, string> = {
  gray: "bg-fg-4",
  accent: "bg-accent",
  green: "bg-emerald-500",
  amber: "bg-amber-500",
  red: "bg-red-500",
  blue: "bg-sky-500",
  purple: "bg-violet-500",
};

const STATUS_TONES: Record<string, Tone> = {
  queued: "gray",
  running: "blue",
  paused: "amber",
  waiting: "amber",
  success: "green",
  completed: "green",
  failed: "red",
  rejected: "red",
  open: "accent",
  active: "green",
  suspended: "red",
  archived: "gray",
};

const STATUS_LABELS: Record<string, string> = { waiting: "Waiting", success: "Succeeded" };

function statusTone(status: string): Tone {
  return STATUS_TONES[status] ?? "gray";
}

/** A status as a coloured dot and a word; the dot pulses while work is in progress. */
export function StatusBadge({ status, label }: { status: string; label?: string }) {
  const tone = statusTone(status);
  const live = status === "running" || status === "queued";
  return (
    <span
      className={classNames(
        "inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-xs font-medium whitespace-nowrap ring-1 ring-inset",
        TONES[tone],
      )}
    >
      <span className={classNames("size-1.5 rounded-full", DOTS[tone], live && "animate-pulse")} aria-hidden />
      {label ?? STATUS_LABELS[status] ?? status.charAt(0).toUpperCase() + status.slice(1)}
    </span>
  );
}

// --- Layout ------------------------------------------------------------------------------

/** Standard page width and padding inside the app shell. */
export function Page({ children, wide = false }: { children: ReactNode; wide?: boolean }) {
  return (
    <div className={classNames("mx-auto w-full px-4 py-6 sm:px-6 lg:px-8", wide ? "max-w-7xl" : "max-w-6xl")}>
      {children}
    </div>
  );
}

export function PageHeader({
  title,
  description,
  actions,
  eyebrow,
}: {
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  /** A short trail above the title, such as the parent page's link. */
  eyebrow?: ReactNode;
}) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-x-4 gap-y-3">
      <div className="min-w-0">
        {eyebrow && <div className="mb-1 flex items-center gap-1.5 text-xs text-fg-3">{eyebrow}</div>}
        <h1 className="text-lg font-semibold tracking-tight text-balance text-fg sm:text-xl">{title}</h1>
        {description && <p className="mt-1 max-w-2xl text-sm text-pretty text-fg-3">{description}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export function Card({
  title,
  actions,
  children,
  className,
  padded = true,
}: {
  title?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
  padded?: boolean;
}) {
  return (
    <section
      className={classNames("min-w-0 rounded-lg border border-line bg-surface shadow-xs", className)}
    >
      {(title || actions) && (
        <header className="flex min-h-11 items-center justify-between gap-3 border-b border-line px-4 py-2.5">
          <h2 className="min-w-0 text-sm font-semibold text-fg">{title}</h2>
          {actions}
        </header>
      )}
      <div className={padded ? "p-4" : undefined}>{children}</div>
    </section>
  );
}

export function Tabs<T extends string>({
  value,
  options,
  onChange,
}: {
  value: T;
  options: { value: T; label: ReactNode }[];
  onChange: (value: T) => void;
}) {
  return (
    <div role="tablist" className="inline-flex rounded-lg bg-muted p-0.5">
      {options.map((option) => (
        <button
          key={option.value}
          type="button"
          role="tab"
          aria-selected={value === option.value}
          onClick={() => onChange(option.value)}
          className={classNames(
            "rounded-md px-3 py-1.5 text-xs font-medium transition-colors",
            value === option.value
              ? "bg-surface text-fg shadow-xs ring-1 ring-line-strong/70"
              : "text-fg-2 hover:text-fg",
          )}
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}

export function Pagination({
  page,
  pageSize,
  total,
  onChange,
}: {
  page: number;
  pageSize: number;
  total: number;
  onChange: (page: number) => void;
}) {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  return (
    <div className="flex items-center justify-between border-t border-line px-4 py-3 text-xs text-fg-3">
      <span>
        {total} {total === 1 ? "item" : "items"} · page {page} of {pages}
      </span>
      <div className="flex gap-2">
        <Button size="sm" disabled={page <= 1} onClick={() => onChange(page - 1)}>
          Previous
        </Button>
        <Button size="sm" disabled={page >= pages} onClick={() => onChange(page + 1)}>
          Next
        </Button>
      </div>
    </div>
  );
}

export function Table({ head, children }: { head: ReactNode[]; children: ReactNode }) {
  return (
    <div className="overflow-x-auto">
      <table className="min-w-full divide-y divide-line text-sm tabular-nums [&_tbody_tr]:transition-colors [&_tbody_tr:hover]:bg-subtle/70">
        <thead className="bg-subtle/60">
          <tr>
            {head.map((cell, index) => (
              <th
                key={index}
                scope="col"
                className="px-4 py-2.5 text-left text-xs font-medium whitespace-nowrap text-fg-3"
              >
                {cell}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-line">{children}</tbody>
      </table>
    </div>
  );
}

export function JsonView({ value }: { value: unknown }) {
  return (
    <pre className="max-h-80 overflow-auto rounded-md border border-line bg-subtle p-3 font-mono text-xs leading-relaxed text-fg-2">
      {value === undefined || value === null ? "null" : JSON.stringify(value, null, 2)}
    </pre>
  );
}

// --- States ------------------------------------------------------------------------------

export function Spinner({ className = "size-5" }: { className?: string }) {
  return (
    <svg className={classNames("animate-spin", className)} viewBox="0 0 24 24" aria-hidden>
      <circle cx="12" cy="12" r="10" fill="none" stroke="currentColor" strokeWidth="3" opacity="0.2" />
      <path d="M22 12a10 10 0 0 0-10-10" fill="none" stroke="currentColor" strokeWidth="3" />
    </svg>
  );
}

export function LoadingState({ label = "Loading…" }: { label?: string }) {
  return (
    <div role="status" className="flex items-center justify-center gap-2 py-16 text-fg-3">
      <Spinner className="size-4" />
      {label}
    </div>
  );
}

export function EmptyState({
  title,
  description,
  action,
  icon,
  compact = false,
}: {
  title: string;
  description?: ReactNode;
  action?: ReactNode;
  icon?: ReactNode;
  compact?: boolean;
}) {
  return (
    <div className={classNames("flex flex-col items-center justify-center px-6 text-center", compact ? "py-8" : "py-14")}>
      <div className="flex size-9 items-center justify-center rounded-lg border border-line bg-subtle text-fg-3 [&_svg]:size-4.5">
        {icon ?? <InboxIcon />}
      </div>
      <p className="mt-3 text-sm font-medium text-fg">{title}</p>
      {description && <p className="mt-1 max-w-sm text-sm text-fg-3">{description}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export function ErrorState({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  return (
    <div className="flex flex-col items-center justify-center px-6 py-14 text-center">
      <AlertIcon className="size-6 text-red-500" />
      <p className="mt-3 font-medium text-fg">This page could not be loaded</p>
      <p className="mt-1 text-fg-3">{errorMessage(error)}</p>
      {onRetry && (
        <Button className="mt-4" onClick={onRetry}>
          Try again
        </Button>
      )}
    </div>
  );
}

export function Alert({
  tone = "red",
  children,
}: {
  tone?: "red" | "amber" | "green" | "accent";
  children: ReactNode;
}) {
  const tones = {
    red: "border-red-200 bg-red-50 text-red-800",
    amber: "border-amber-200 bg-amber-50 text-amber-900",
    green: "border-emerald-200 bg-emerald-50 text-emerald-800",
    accent: "border-accent/25 bg-accent-soft text-accent-fg",
  };
  return (
    <div role={tone === "red" ? "alert" : "status"} className={classNames("rounded-md border px-3 py-2 text-sm", tones[tone])}>
      {children}
    </div>
  );
}

/** Shows a mutation's error message, if any. */
export function ErrorAlert({ error }: { error: unknown }) {
  return error ? <Alert>{errorMessage(error)}</Alert> : null;
}

/** A titled block that starts collapsed; for settings most people never change. */
export function Disclosure({
  title,
  summary,
  children,
  defaultOpen = false,
}: {
  title: string;
  summary?: ReactNode;
  children: ReactNode;
  defaultOpen?: boolean;
}) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <div className="rounded-md border border-line">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
        className="flex w-full items-center gap-2 px-3 py-2 text-left text-xs font-medium text-fg-2 hover:bg-subtle"
      >
        <ChevronRightIcon className={classNames("size-3.5 transition-transform", open && "rotate-90")} />
        <span className="flex-1">{title}</span>
        {!open && summary && <span className="font-normal text-fg-3">{summary}</span>}
      </button>
      {open && <div className="space-y-3 border-t border-line p-3">{children}</div>}
    </div>
  );
}

/** A number with a label, for the overview; a link when it leads to the items it counts. */
export function Stat({
  label,
  value,
  hint,
  tone,
  to,
}: {
  label: string;
  value: ReactNode;
  hint?: ReactNode;
  tone?: "green" | "red" | "amber" | "accent";
  to?: string;
}) {
  const dot = { green: "bg-emerald-500", red: "bg-red-500", amber: "bg-amber-500", accent: "bg-accent" };
  const body = (
    <>
      <p className="flex items-center gap-1.5 text-xs font-medium text-fg-3">
        {tone && <span className={classNames("size-1.5 rounded-full", dot[tone])} aria-hidden />}
        {label}
      </p>
      <p className="mt-1.5 text-[1.625rem] leading-none font-semibold tracking-tight text-fg tabular-nums">{value}</p>
      {hint && <p className="mt-1.5 truncate text-xs text-fg-3">{hint}</p>}
    </>
  );
  // Stats sit side by side in one bordered strip (see the overview), so each cell has no border of its own.
  const box = "block bg-surface px-4 py-3.5";
  return to ? (
    <Link to={to} className={classNames(box, "transition-colors hover:bg-subtle")}>
      {body}
    </Link>
  ) : (
    <div className={box}>{body}</div>
  );
}

export interface MenuItem {
  label: string;
  icon?: ReactNode;
  onSelect: () => void;
  danger?: boolean;
  disabled?: boolean;
}

/** A "more actions" button with a small menu; Escape or a click outside closes it. */
export function Menu({ label, items }: { label: string; items: MenuItem[] }) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (event: MouseEvent | KeyboardEvent) => {
      if (event instanceof KeyboardEvent ? event.key === "Escape" : !root.current?.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", close);
    root.current?.querySelector<HTMLButtonElement>('[role="menuitem"]:not(:disabled)')?.focus();
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", close);
    };
  }, [open]);
  const move = (event: React.KeyboardEvent) => {
    if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
    event.preventDefault();
    const all = [...(root.current?.querySelectorAll<HTMLButtonElement>('[role="menuitem"]:not(:disabled)') ?? [])];
    const at = all.indexOf(document.activeElement as HTMLButtonElement);
    all.at((at + (event.key === "ArrowDown" ? 1 : -1)) % all.length)?.focus();
  };
  return (
    <div ref={root} className="relative">
      <button
        type="button"
        aria-label={label}
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
        className="flex size-8 items-center justify-center rounded-md text-fg-3 transition-colors hover:bg-muted hover:text-fg"
      >
        <MoreIcon className="size-4" />
      </button>
      {open && (
        <div
          role="menu"
          aria-label={label}
          onKeyDown={move}
          className="glass animate-pop absolute right-0 z-30 mt-1 w-48 rounded-lg p-1"
        >
          {items.map((item) => (
            <button
              key={item.label}
              type="button"
              role="menuitem"
              disabled={item.disabled}
              onClick={() => {
                setOpen(false);
                item.onSelect();
              }}
              className={classNames(
                "flex w-full items-center gap-2 rounded-md px-2.5 py-1.5 text-left text-sm transition-colors focus:outline-none disabled:opacity-40 [&_svg]:size-4",
                item.danger ? "text-red-600 hover:bg-red-50 focus:bg-red-50" : "text-fg-2 hover:bg-muted focus:bg-muted",
              )}
            >
              {item.icon}
              {item.label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

export function SearchInput({
  value,
  onChange,
  placeholder,
  label,
}: {
  value: string;
  onChange: (value: string) => void;
  placeholder: string;
  label: string;
}) {
  return (
    <div className="relative w-full sm:w-64">
      <SearchIcon className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-fg-4" />
      <input
        type="search"
        aria-label={label}
        placeholder={placeholder}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className={classNames(CONTROL, "h-8 border-line-strong py-1 pl-8 text-sm")}
      />
    </div>
  );
}

// --- Forms -------------------------------------------------------------------------------

const CONTROL =
  "block w-full rounded-md border bg-surface px-3 py-2 text-sm text-fg shadow-xs transition-[border-color,box-shadow] duration-150 placeholder:text-fg-4 hover:border-fg-4/70 focus:border-accent focus:ring-3 focus:ring-accent/20 focus:outline-none disabled:bg-subtle disabled:text-fg-3";

function controlClass(invalid: boolean, className?: string) {
  return classNames(CONTROL, invalid ? "border-red-400" : "border-line-strong", className);
}

/** A label, a control and its hint or error. The child receives the generated id. */
export function Field({
  label,
  error,
  hint,
  required,
  children,
}: {
  label: ReactNode;
  error?: string;
  hint?: ReactNode;
  required?: boolean;
  children: (id: string) => ReactNode;
}) {
  const id = useId();
  return (
    <div className="space-y-1.5">
      <label htmlFor={id} className="block break-words text-xs font-medium text-fg-2">
        {label}
        {required && <span className="ml-0.5 text-red-500" aria-hidden>*</span>}
      </label>
      {children(id)}
      {error ? (
        <p className="text-xs text-red-600" role="alert">{error}</p>
      ) : (
        hint && <p className="text-xs text-fg-3">{hint}</p>
      )}
    </div>
  );
}

export function Input({
  invalid = false,
  className,
  ...rest
}: ComponentProps<"input"> & { invalid?: boolean }) {
  return <input aria-invalid={invalid || undefined} className={controlClass(invalid, className)} {...rest} />;
}

export function Textarea({
  invalid = false,
  className,
  ...rest
}: ComponentProps<"textarea"> & { invalid?: boolean }) {
  return (
    <textarea aria-invalid={invalid || undefined} className={controlClass(invalid, className)} {...rest} />
  );
}

export function Select({
  invalid = false,
  className,
  children,
  ...rest
}: ComponentProps<"select"> & { invalid?: boolean }) {
  return (
    <select aria-invalid={invalid || undefined} className={controlClass(invalid, className)} {...rest}>
      {children}
    </select>
  );
}

// --- Dialogs -----------------------------------------------------------------------------

const FOCUSABLE = 'a[href], button, input, select, textarea, [tabindex]:not([tabindex="-1"])';

export function Modal({
  open,
  title,
  onClose,
  children,
  footer,
  wide = false,
}: {
  open: boolean;
  title: string;
  onClose: () => void;
  children: ReactNode;
  footer?: ReactNode;
  wide?: boolean;
}) {
  const dialog = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const trigger = document.activeElement as HTMLElement | null;
    const focusable = () =>
      [...(dialog.current?.querySelectorAll<HTMLElement>(FOCUSABLE) ?? [])].filter((el) => !el.hasAttribute("disabled"));
    // Start on the first field if there is one, otherwise on the dialog itself, never on Close.
    (dialog.current?.querySelector<HTMLElement>("input, select, textarea") ?? dialog.current)?.focus();
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
      if (event.key !== "Tab") return;
      const all = focusable();
      const first = all[0], last = all.at(-1);
      if (!first || !last) return;
      if (event.shiftKey && (document.activeElement === first || document.activeElement === dialog.current)) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      trigger?.focus?.();
    };
  }, [open, onClose]);

  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center bg-[#090c0d]/40 p-4 pt-[8vh] dark:bg-black/60">
      <div className="absolute inset-0" onClick={onClose} aria-hidden />
      <div
        ref={dialog}
        role="dialog"
        aria-modal="true"
        aria-label={title}
        tabIndex={-1}
        className={classNames(
          // The body scrolls inside the dialog, so the header and the Save/Cancel footer stay in view.
          "animate-pop relative flex max-h-[86vh] w-full flex-col rounded-xl border border-line bg-surface shadow-2xl outline-none",
          wide ? "max-w-2xl" : "max-w-md",
        )}
      >
        <header className="flex shrink-0 items-center justify-between gap-3 border-b border-line px-5 py-3.5">
          <h2 className="min-w-0 truncate text-[15px] font-semibold text-fg">{title}</h2>
          <button
            type="button"
            onClick={onClose}
            className="rounded-md p-1 text-fg-4 hover:bg-muted hover:text-fg-2"
            aria-label="Close"
          >
            <CloseIcon className="size-4" />
          </button>
        </header>
        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto overscroll-contain px-5 py-4">{children}</div>
        {footer && (
          <footer className="flex shrink-0 justify-end gap-2 rounded-b-xl border-t border-line bg-subtle px-5 py-3">
            {footer}
          </footer>
        )}
      </div>
    </div>
  );
}

export function ConfirmDialog({
  open,
  title,
  message,
  confirmLabel = "Confirm",
  danger = false,
  loading = false,
  error,
  onConfirm,
  onClose,
}: {
  open: boolean;
  title: string;
  message: ReactNode;
  confirmLabel?: string;
  danger?: boolean;
  loading?: boolean;
  error?: unknown;
  onConfirm: () => void;
  onClose: () => void;
}) {
  return (
    <Modal
      open={open}
      title={title}
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant={danger ? "danger" : "primary"} loading={loading} onClick={onConfirm}>
            {confirmLabel}
          </Button>
        </>
      }
    >
      <div className="text-sm text-fg-2">{message}</div>
      <ErrorAlert error={error} />
    </Modal>
  );
}
