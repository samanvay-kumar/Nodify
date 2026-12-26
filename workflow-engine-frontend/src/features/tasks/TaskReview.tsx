import { useState } from "react";
import { Link } from "react-router";

import { apiDownload } from "../../api/client";
import type { TaskDetail, TaskField, User } from "../../api/types";
import { AlertIcon, CheckIcon, CloseIcon, DownloadIcon, HistoryIcon, InfoIcon, TrashIcon } from "../../components/icons";
import {
  Alert,
  Badge,
  Button,
  Card,
  ErrorAlert,
  ErrorState,
  Field,
  Input,
  LoadingState,
  Select,
  StatusBadge,
} from "../../components/ui";
import { classNames, errorMessage, fieldErrors, fieldLabel, formatBytes, formatDateTime, formatValue, timeAgo } from "../../lib/utils";
import { useUsers } from "../admin/api";
import { useTenantUser } from "../auth/api";
import { useCompleteTask, useReassignTask, useTask, useUploadFile } from "./api";

type Values = Record<string, unknown>;
type Decision = "complete" | "reject";

/**
 * One task, in the order a reviewer needs it: what it is, the values the workflow chose to show,
 * how to judge it, the form, and what each decision does next. Everything shown was resolved and
 * stored when the task opened; nothing here reads the run's payload.
 */
export function TaskReview({ taskId }: { taskId: string }) {
  const user = useTenantUser();
  const task = useTask(taskId);

  if (task.isPending) return <LoadingState />;
  if (task.isError) return <ErrorState error={task.error} onRetry={() => void task.refetch()} />;
  const data = task.data;
  const open = data.status === "open";
  const canDecide = open && data.assignee_id === user.id;

  return (
    <article aria-label={data.title} className="space-y-4">
      <TaskOverview task={data} isAdmin={user.role === "admin"} canDecide={canDecide} />
      {data.instructions && (
        <section aria-label="What to check" className="rounded-lg border border-line border-l-accent bg-surface px-4 py-3 shadow-xs border-l-2">
          <h2 className="flex items-center gap-2 text-sm font-semibold text-fg">
            <InfoIcon className="size-4 shrink-0 text-accent-fg" /> What to check
          </h2>
          <p className="mt-1.5 max-w-prose text-sm leading-relaxed whitespace-pre-wrap text-fg-2">{data.instructions}</p>
        </section>
      )}
      <RequestDetails task={data} />
      {canDecide ? (
        <DecisionForm key={data.id} task={data} />
      ) : open ? (
        <Card title="Response">
          <Alert tone="amber">
            This task is assigned to <strong className="font-medium">{data.assignee_name}</strong>; only they can
            complete or reject it.
          </Alert>
          {user.role === "admin" && <Reassign task={data} />}
          <div className="mt-4">
            <NextSteps task={data} />
          </div>
        </Card>
      ) : (
        <CompletedDetails task={data} />
      )}
    </article>
  );
}

function TaskOverview({ task, isAdmin, canDecide }: { task: TaskDetail; isAdmin: boolean; canDecide: boolean }) {
  return (
    <section className="rounded-lg border border-line bg-surface p-4 shadow-xs sm:p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="text-xs font-medium text-fg-3">{task.workflow_name}</p>
          <h1 className="mt-0.5 text-lg font-semibold tracking-tight break-words text-fg">{task.title}</h1>
        </div>
        <StatusBadge status={task.status} />
      </div>
      {canDecide && (
        <p className="mt-3 rounded-md bg-accent-soft px-3 py-2 text-sm text-accent-fg">
          Your decision is needed. Review the request below, fill in your response, then complete or reject.
        </p>
      )}
      <dl className="mt-4 grid grid-cols-2 gap-x-4 gap-y-3 text-sm sm:grid-cols-4">
        <Meta label="Assigned to">
          {task.assignee_name}
          {!task.assignee_active && <span className="ml-1.5"><Badge tone="red">inactive</Badge></span>}
        </Meta>
        <Meta label="Opened">
          <span title={formatDateTime(task.created_at)}>{timeAgo(task.created_at)}</span>
        </Meta>
        <Meta label={task.decided_at ? "Decided" : "Run"}>
          {task.decided_at ? (
            <span title={formatDateTime(task.decided_at)}>{timeAgo(task.decided_at)}</span>
          ) : (
            "Paused until a decision"
          )}
        </Meta>
        {isAdmin && (
          <Meta label="Execution">
            <Link to={`/runs/${task.run_id}`} className="inline-flex items-center gap-1 font-medium text-accent hover:underline">
              <HistoryIcon className="size-3.5" /> View run
            </Link>
          </Meta>
        )}
      </dl>
    </section>
  );
}

function Meta({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs text-fg-3">{label}</dt>
      <dd className="mt-0.5 break-words text-fg">{children}</dd>
    </div>
  );
}

function RequestDetails({ task }: { task: TaskDetail }) {
  const context = task.context ?? [];
  return (
    <Card
      title="Submitted with the request"
      actions={<span className="text-xs text-fg-3">Read only</span>}
    >
      {context.length === 0 ? (
        <p className="text-sm text-fg-3">
          This step does not show any request details. The task title and instructions describe what to review.
        </p>
      ) : (
        <dl className="grid gap-x-6 gap-y-3 sm:grid-cols-2">
          {context.map((item, index) => (
            <div key={`${item.label}-${index}`} className="min-w-0 rounded-md bg-subtle/70 px-3 py-2">
              <dt className="text-xs font-medium text-fg-3">{item.label}</dt>
              <dd className="mt-0.5 text-sm break-words whitespace-pre-wrap text-fg">{formatValue(item.value)}</dd>
            </div>
          ))}
        </dl>
      )}
    </Card>
  );
}

function outcomeText(next: string | null | undefined): string {
  return next ? `Continues to “${next}”` : "Ends the run";
}

/** What each decision does, read from the run's own version of the graph. */
function NextSteps({ task, taken }: { task: TaskDetail; taken?: Decision }) {
  const items = task.outcomes.filter((o) => !taken || o.decision === taken);
  return (
    <div>
      <p className="text-xs font-medium text-fg-3">{taken ? "What happened next" : "What each decision does"}</p>
      <ul className="mt-1.5 space-y-1 text-sm">
        {items.map((o) => (
          <li key={o.decision} className="flex items-center gap-2 text-fg-2">
            <DecisionMark decision={o.decision} />
            <span className="font-medium text-fg">{o.decision === "complete" ? "Complete" : "Reject"}</span>
            <span aria-hidden className="text-fg-4">→</span>
            <span>{outcomeText(o.next_step)}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function DecisionMark({ decision }: { decision: Decision }) {
  return decision === "complete" ? (
    <span className="flex size-5 items-center justify-center rounded-full bg-emerald-100 text-emerald-700"><CheckIcon className="size-3" /></span>
  ) : (
    <span className="flex size-5 items-center justify-center rounded-full bg-red-100 text-red-700"><CloseIcon className="size-3" /></span>
  );
}

function initialValues(fields: TaskField[]): Values {
  return Object.fromEntries(fields.map((f) => [f.name, f.default ?? (f.type === "multi_select" ? [] : "")]));
}

function isBlank(value: unknown): boolean {
  return value === "" || value === null || value === undefined || (Array.isArray(value) && value.length === 0);
}

function DecisionForm({ task }: { task: TaskDetail }) {
  const complete = useCompleteTask(task.id);
  const [values, setValues] = useState<Values>(() => initialValues(task.form_schema));
  const [decision, setDecision] = useState<Decision | null>(null);
  const errors = fieldErrors(complete.error, "fields.");
  const otherError = complete.error && Object.keys(errors).length === 0 ? complete.error : null;
  // Locked from the first click until the server answers; a success leaves it locked while the
  // task reloads as decided, so a second click can never send a second decision.
  const locked = complete.isPending || complete.isSuccess;
  const next = (choice: Decision) => task.outcomes.find((o) => o.decision === choice)?.next_step;

  const submit = (choice: Decision) => {
    if (locked) return;
    setDecision(choice);
    // Blank optional fields are left out, so the server applies its defaults.
    const fields = Object.fromEntries(Object.entries(values).filter(([, value]) => !isBlank(value)));
    complete.mutate({ decision: choice, fields });
  };

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        submit("complete");
      }}
      className="space-y-4"
    >
      <Card
        title="Your response"
        actions={
          task.form_schema.some((f) => f.required) ? (
            <span className="text-xs text-fg-3">
              <span className="text-red-500" aria-hidden>*</span> Required to complete
            </span>
          ) : undefined
        }
      >
        <fieldset disabled={locked} className="space-y-4">
          {task.form_schema.length === 0 && <p className="text-sm text-fg-3">This task has no form fields: only your decision is needed.</p>}
          {task.form_schema.map((field) => (
            <FormField
              key={field.name}
              field={field}
              value={values[field.name]}
              error={errors[field.name]}
              onChange={(value) => setValues({ ...values, [field.name]: value })}
            />
          ))}
        </fieldset>
      </Card>
      <Card title="Decision and next steps">
        <div className="grid gap-3 sm:grid-cols-2">
          <DecisionOption
            decision="complete"
            title="Complete"
            detail={outcomeText(next("complete"))}
            hint="Submits the form; required fields must be filled."
            loading={complete.isPending && decision === "complete"}
            disabled={locked}
            onChoose={() => submit("complete")}
          />
          <DecisionOption
            decision="reject"
            title="Reject"
            detail={outcomeText(next("reject"))}
            hint="Required fields are optional when rejecting."
            loading={complete.isPending && decision === "reject"}
            disabled={locked}
            onChoose={() => submit("reject")}
          />
        </div>
        <div className="mt-3 space-y-2">
          <ErrorAlert error={otherError} />
          {Object.keys(errors).length > 0 && <Alert>Some fields need attention; they are marked above.</Alert>}
          {complete.isSuccess && (
            <Alert tone="green">Decision recorded. The workflow has resumed.</Alert>
          )}
        </div>
      </Card>
    </form>
  );
}

function DecisionOption({
  decision,
  title,
  detail,
  hint,
  loading,
  disabled,
  onChoose,
}: {
  decision: Decision;
  title: string;
  detail: string;
  hint: string;
  loading: boolean;
  disabled: boolean;
  onChoose: () => void;
}) {
  const positive = decision === "complete";
  return (
    <div
      className={classNames(
        "flex flex-col rounded-lg border p-3",
        positive ? "border-emerald-200 bg-emerald-50/50" : "border-red-200 bg-red-50/40",
      )}
    >
      <p className="flex items-center gap-2 text-sm font-medium text-fg">
        <DecisionMark decision={decision} /> {detail}
      </p>
      <p className="mt-1 mb-3 text-xs text-fg-3">{hint}</p>
      <Button
        type={positive ? "submit" : "button"}
        variant={positive ? "success" : "danger"}
        className="mt-auto w-full"
        loading={loading}
        disabled={disabled}
        onClick={positive ? undefined : onChoose}
      >
        {title}
      </Button>
    </div>
  );
}

function CompletedDetails({ task }: { task: TaskDetail }) {
  const decision: Decision = task.status === "completed" ? "complete" : "reject";
  return (
    <Card title="Outcome">
      <div
        className={classNames(
          "flex flex-wrap items-center gap-x-3 gap-y-1 rounded-md px-3 py-2 text-sm",
          decision === "complete" ? "bg-emerald-50 text-emerald-900" : "bg-red-50 text-red-900",
        )}
      >
        <DecisionMark decision={decision} />
        <strong className="font-medium">{decision === "complete" ? "Completed" : "Rejected"}</strong>
        <span>
          by {task.decided_by_name ?? "a former user"} · {formatDateTime(task.decided_at)}
        </span>
      </div>
      <div className="mt-4">
        <NextSteps task={task} taken={decision} />
      </div>
      <h3 className="mt-5 mb-1 text-xs font-medium text-fg-3">Submitted response</h3>
      <SubmittedValues fields={task.form_schema} values={task.form_data ?? {}} />
    </Card>
  );
}

function Reassign({ task }: { task: TaskDetail }) {
  const users = useUsers();
  const reassign = useReassignTask();
  const [assignee, setAssignee] = useState("");
  const options = users.data?.filter((u) => u.is_active && u.id !== task.assignee_id) ?? [];
  return (
    <div className="mt-3 flex flex-wrap items-end gap-2">
      <div className="min-w-48 flex-1">
        <Field label="Reassign to">
          {(id) => (
            <Select id={id} value={assignee} onChange={(e) => setAssignee(e.target.value)}>
              <option value="">Choose a person…</option>
              {options.map((u) => (
                <option key={u.id} value={u.id}>
                  {u.name}
                </option>
              ))}
            </Select>
          )}
        </Field>
      </div>
      <Button
        disabled={!assignee}
        loading={reassign.isPending}
        onClick={() => reassign.mutate({ taskId: task.id, assigneeId: assignee }, { onSuccess: () => setAssignee("") })}
      >
        Reassign
      </Button>
      <div className="w-full">
        <ErrorAlert error={reassign.error} />
        {!task.assignee_active && (
          <p className="mt-1 flex items-center gap-1.5 text-xs text-red-700">
            <AlertIcon className="size-3.5" /> The assignee is inactive, so this run cannot continue until it is reassigned.
          </p>
        )}
      </div>
    </div>
  );
}

/** The form as the assignee will see it, read-only; the builder shows it for the chosen task form. */
export function TaskFormPreview({ fields }: { fields: TaskField[] }) {
  if (fields.length === 0) return <p className="text-sm text-fg-3">This form has no fields: the assignee only decides.</p>;
  return (
    <fieldset disabled className="space-y-3">
      {fields.map((field) => (
        <FormField key={field.name} field={field} value={initialValues([field])[field.name]} onChange={() => undefined} />
      ))}
    </fieldset>
  );
}

function FormField({
  field,
  value,
  error,
  onChange,
}: {
  field: TaskField;
  value: unknown;
  error?: string;
  onChange: (value: unknown) => void;
}) {
  const users = useUsers();
  const text = typeof value === "string" || typeof value === "number" ? String(value) : "";

  return (
    <Field label={fieldLabel(field.name)} required={field.required} error={error}>
      {(id) => {
        switch (field.type) {
          case "text":
            return <Input id={id} value={text} invalid={!!error} onChange={(e) => onChange(e.target.value)} />;
          case "number":
            return (
              <Input
                id={id}
                type="number"
                step="any"
                value={text}
                invalid={!!error}
                onChange={(e) => onChange(e.target.value === "" ? "" : Number(e.target.value))}
              />
            );
          case "date":
            return <Input id={id} type="date" value={text} invalid={!!error} onChange={(e) => onChange(e.target.value)} />;
          case "single_select":
            return (
              <Select id={id} value={text} invalid={!!error} onChange={(e) => onChange(e.target.value)}>
                <option value="">Select…</option>
                {field.options?.map((option) => (
                  <option key={option}>{option}</option>
                ))}
              </Select>
            );
          case "multi_select": {
            const selected = Array.isArray(value) ? (value as string[]) : [];
            return (
              <div id={id} className="flex flex-wrap gap-x-4 gap-y-2">
                {field.options?.map((option) => (
                  <label key={option} className="flex items-center gap-2 text-sm text-fg-2">
                    <input
                      type="checkbox"
                      className="size-4 rounded border-line-strong text-accent"
                      checked={selected.includes(option)}
                      onChange={(e) =>
                        onChange(e.target.checked ? [...selected, option] : selected.filter((o) => o !== option))
                      }
                    />
                    {option}
                  </label>
                ))}
              </div>
            );
          }
          case "file":
            return <FileInput id={id} value={text} onChange={onChange} />;
          case "user":
            return (
              <Select id={id} value={text} invalid={!!error} onChange={(e) => onChange(e.target.value)}>
                <option value="">Select a user…</option>
                {users.data
                  ?.filter((u) => u.is_active)
                  .map((u) => (
                    <option key={u.id} value={u.id}>
                      {u.name}
                    </option>
                  ))}
              </Select>
            );
        }
      }}
    </Field>
  );
}

function FileInput({ id, value, onChange }: { id: string; value: string; onChange: (value: unknown) => void }) {
  const upload = useUploadFile();
  const [uploaded, setUploaded] = useState<{ name: string; size: number } | null>(null);

  if (value) {
    return (
      <div className="flex items-center justify-between rounded-md border border-line bg-subtle px-3 py-2 text-sm">
        <span className="truncate">
          {uploaded ? `${uploaded.name} · ${formatBytes(uploaded.size)}` : "Attached file"}
        </span>
        <button
          type="button"
          className="text-fg-4 hover:text-red-600"
          aria-label="Remove file"
          onClick={() => {
            setUploaded(null);
            onChange("");
          }}
        >
          <TrashIcon className="size-4" />
        </button>
      </div>
    );
  }
  return (
    <div className="space-y-1.5">
      <input
        id={id}
        type="file"
        disabled={upload.isPending}
        className="block w-full text-sm text-fg-2 file:mr-3 file:rounded-md file:border-0 file:bg-accent-soft file:px-3 file:py-2 file:text-sm file:font-medium file:text-accent-fg hover:file:bg-muted"
        onChange={(e) => {
          const file = e.target.files?.[0];
          if (!file) return;
          upload.mutate(file, {
            onSuccess: (stored) => {
              setUploaded({ name: stored.filename, size: stored.size_bytes });
              onChange(stored.id);
            },
          });
        }}
      />
      {upload.isPending && <p className="text-xs text-fg-3">Uploading…</p>}
      {upload.isError && <p className="text-xs text-red-600">{errorMessage(upload.error)}</p>}
      <p className="text-xs text-fg-3">Up to 10 MB.</p>
    </div>
  );
}

function SubmittedValues({ fields, values }: { fields: TaskField[]; values: Values }) {
  const users = useUsers();
  if (fields.length === 0) return <p className="text-sm text-fg-3">This task has no form fields.</p>;
  return (
    <dl className="divide-y divide-line">
      {fields.map((field) => (
        <div key={field.name} className="grid grid-cols-3 gap-4 py-2.5">
          <dt className="text-sm text-fg-3">{fieldLabel(field.name)}</dt>
          <dd className="col-span-2 text-sm text-fg">
            <ValueView field={field} value={values[field.name]} users={users.data ?? []} />
          </dd>
        </div>
      ))}
    </dl>
  );
}

function ValueView({ field, value, users }: { field: TaskField; value: unknown; users: User[] }) {
  const [error, setError] = useState<string | null>(null);
  if (isBlank(value)) return <span className="text-fg-4">—</span>;
  if (field.type === "file" && typeof value === "string") {
    return (
      <span className="flex items-center gap-2">
        <Button
          size="sm"
          icon={<DownloadIcon className="size-3.5" />}
          onClick={() => {
            setError(null);
            apiDownload(`/api/files/${value}`, "attachment").catch((e: unknown) => setError(errorMessage(e)));
          }}
        >
          Download
        </Button>
        {error && <span className="text-xs text-red-600">{error}</span>}
      </span>
    );
  }
  if (field.type === "user") return <>{users.find((u) => u.id === value)?.name ?? String(value)}</>;
  if (Array.isArray(value)) return <>{value.join(", ")}</>;
  return <>{String(value)}</>;
}
