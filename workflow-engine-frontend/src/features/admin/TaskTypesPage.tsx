import { useState, type FormEvent } from "react";

import type { FieldType, TaskField, TaskType } from "../../api/types";
import { PlusIcon, TrashIcon } from "../../components/icons";
import {
  Badge,
  Button,
  Card,
  ConfirmDialog,
  EmptyState,
  ErrorAlert,
  ErrorState,
  Field,
  Input,
  LoadingState,
  Modal,
  Page,
  PageHeader,
  Select,
} from "../../components/ui";
import { fieldErrors, fieldLabel } from "../../lib/utils";
import { useDeleteTaskType, useSaveTaskType, useTaskTypes } from "../tasks/api";

const FIELD_TYPES: { value: FieldType; label: string }[] = [
  { value: "text", label: "Text" },
  { value: "number", label: "Number" },
  { value: "date", label: "Date" },
  { value: "single_select", label: "Single select" },
  { value: "multi_select", label: "Multi select" },
  { value: "file", label: "File upload" },
  { value: "user", label: "User" },
];

const isSelect = (type: FieldType) => type === "single_select" || type === "multi_select";

type Dialog = { kind: "edit"; taskType?: TaskType } | { kind: "delete"; taskType: TaskType } | null;

export function TaskTypesPage() {
  const taskTypes = useTaskTypes();
  const [dialog, setDialog] = useState<Dialog>(null);
  const close = () => setDialog(null);

  return (
    <Page>
      <PageHeader
        title="Task forms"
        description="The forms people fill in when a workflow asks them for a decision. A task keeps the form as it was when the task opened."
        actions={
          <Button variant="primary" icon={<PlusIcon className="size-4" />} onClick={() => setDialog({ kind: "edit" })}>
            New task form
          </Button>
        }
      />
      {taskTypes.isPending ? (
        <LoadingState />
      ) : taskTypes.isError ? (
        <ErrorState error={taskTypes.error} onRetry={() => void taskTypes.refetch()} />
      ) : taskTypes.data.length === 0 ? (
        <Card>
          <EmptyState title="No task forms" description="Create one before adding human task nodes to a workflow." />
        </Card>
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          {taskTypes.data.map((taskType) => (
            <Card
              key={taskType.id}
              title={taskType.name}
              actions={
                <div className="flex gap-1">
                  <Button size="sm" variant="ghost" onClick={() => setDialog({ kind: "edit", taskType })}>
                    Edit
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    className="text-red-600 hover:bg-red-50"
                    onClick={() => setDialog({ kind: "delete", taskType })}
                  >
                    Delete
                  </Button>
                </div>
              }
            >
              {taskType.fields.length === 0 ? (
                <p className="text-sm text-fg-3">No fields: the assignee only completes or rejects.</p>
              ) : (
                <ul className="space-y-1.5">
                  {taskType.fields.map((field) => (
                    <li key={field.name} className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
                      <span className="min-w-0 font-medium text-fg">{fieldLabel(field.name)}</span>
                      <code className="min-w-0 break-all font-mono text-xs text-fg-4">{field.name}</code>
                      <Badge>{FIELD_TYPES.find((t) => t.value === field.type)?.label ?? field.type}</Badge>
                      {field.required && <Badge tone="accent">required</Badge>}
                      {isSelect(field.type) && (
                        <span className="min-w-0 break-words text-xs text-fg-3">{field.options?.join(", ")}</span>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          ))}
        </div>
      )}
      {dialog?.kind === "edit" && <TaskTypeDialog taskType={dialog.taskType} onClose={close} />}
      {dialog?.kind === "delete" && <DeleteDialog taskType={dialog.taskType} onClose={close} />}
    </Page>
  );
}

interface FieldRow {
  name: string;
  type: FieldType;
  required: boolean;
  options: string;
  /** The default as typed; types without a default input keep `kept` instead. */
  defaultText: string;
  kept: unknown;
}

const FIELD_NAME = /^[A-Za-z_][A-Za-z0-9_]{0,63}$/;
const hasDefaultInput = (type: FieldType) => type !== "file" && type !== "user";
const splitList = (text: string) => text.split(",").map((o) => o.trim()).filter(Boolean);

function toRow(field: TaskField): FieldRow {
  const value = field.default;
  const defaultText =
    value === null || value === undefined ? "" : Array.isArray(value) ? value.join(", ") : String(value);
  return {
    name: field.name,
    type: field.type,
    required: field.required ?? false,
    options: (field.options ?? []).join(", "),
    defaultText,
    kept: value ?? null,
  };
}

function defaultValue(row: FieldRow): unknown {
  if (!hasDefaultInput(row.type)) return row.kept;
  const text = row.defaultText.trim();
  if (!text) return null;
  if (row.type === "number") return Number.isFinite(Number(text)) ? Number(text) : text;
  if (row.type === "multi_select") return splitList(text);
  return text;
}

/** Client-side checks the server repeats; they only make the mistake visible before Save. */
function rowProblems(rows: FieldRow[]): Map<number, string> {
  const problems = new Map<number, string>();
  const seen = new Map<string, number>();
  rows.forEach((row, index) => {
    const name = row.name.trim();
    if (!name) problems.set(index, "Give the field a name.");
    else if (!FIELD_NAME.test(name))
      problems.set(index, "Use letters, digits and underscores, starting with a letter or underscore.");
    else if (seen.has(name)) {
      problems.set(index, `Another field is already called “${name}”. Field names must be unique.`);
      problems.set(seen.get(name)!, `Another field is already called “${name}”. Field names must be unique.`);
    } else seen.set(name, index);
    if (isSelect(row.type) && splitList(row.options).length === 0 && !problems.has(index))
      problems.set(index, "Add at least one option.");
  });
  return problems;
}

const ROW_LABEL = "mb-1 block text-xs font-medium text-fg-2";

function TaskTypeDialog({ taskType, onClose }: { taskType?: TaskType; onClose: () => void }) {
  const save = useSaveTaskType();
  const [name, setName] = useState(taskType?.name ?? "");
  const [rows, setRows] = useState<FieldRow[]>(() => taskType?.fields.map(toRow) ?? []);
  const [submitted, setSubmitted] = useState(false);
  const errors = fieldErrors(save.error);
  const problems = rowProblems(rows);
  const update = (index: number, patch: Partial<FieldRow>) =>
    setRows(rows.map((row, i) => (i === index ? { ...row, ...patch } : row)));

  const submit = (event: FormEvent) => {
    event.preventDefault();
    setSubmitted(true);
    if (problems.size > 0) return;
    const fields: TaskField[] = rows.map((row) => ({
      name: row.name.trim(),
      type: row.type,
      required: row.required,
      default: defaultValue(row),
      options: isSelect(row.type) ? splitList(row.options) : [],
    }));
    save.mutate({ id: taskType?.id, body: { name, fields } }, { onSuccess: onClose });
  };

  return (
    <Modal
      open
      wide
      title={taskType ? `Edit ${taskType.name}` : "New task form"}
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" form="task-type-form" variant="primary" loading={save.isPending}>
            {taskType ? "Save changes" : "Create form"}
          </Button>
        </>
      }
    >
      <form id="task-type-form" onSubmit={submit} noValidate className="space-y-4">
        <Field label="Name" required error={errors.name}>
          {(id) => <Input id={id} required value={name} onChange={(e) => setName(e.target.value)} />}
        </Field>
        <fieldset className="space-y-3">
          <legend className="mb-1 text-xs font-medium text-fg-2">Form fields</legend>
          {rows.length === 0 && (
            <p className="text-sm text-fg-3">No fields yet: the assignee will only complete or reject.</p>
          )}
          {rows.map((row, index) => {
            const problem =
              (submitted || row.name.trim() ? problems.get(index) : undefined) ??
              Object.entries(errors).find(([key]) => key.startsWith(`fields.${index}`))?.[1];
            const ids = `task-field-${index}`;
            return (
              <div
                key={index}
                role="group"
                aria-label={`Field ${index + 1}${row.name ? `: ${row.name}` : ""}`}
                className="rounded-lg border border-line bg-subtle/50 p-3"
              >
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-[minmax(12rem,1fr)_10.5rem_auto_auto] sm:items-end">
                  <div className="min-w-0">
                    <label htmlFor={`${ids}-name`} className={ROW_LABEL}>
                      Field key
                    </label>
                    <Input id={`${ids}-name`} placeholder="e.g. refund_reason" className="font-mono"
                      value={row.name} invalid={!!problem} aria-invalid={!!problem}
                      aria-describedby={problem ? `${ids}-problem` : undefined}
                      onChange={(e) => update(index, { name: e.target.value })} />
                    {row.name.trim() && !problem && (
                      <p className="mt-1 truncate text-xs text-fg-3">
                        Reviewers see <span className="font-medium text-fg-2">{fieldLabel(row.name.trim())}</span>
                      </p>
                    )}
                  </div>
                  <div className="min-w-0">
                    <label htmlFor={`${ids}-type`} className={ROW_LABEL}>
                      Field type
                    </label>
                    <Select id={`${ids}-type`} value={row.type}
                      onChange={(e) => update(index, { type: e.target.value as FieldType })}>
                      {FIELD_TYPES.map((t) => (
                        <option key={t.value} value={t.value}>
                          {t.label}
                        </option>
                      ))}
                    </Select>
                  </div>
                  <label className="flex h-9 items-center gap-2 text-sm text-fg-2">
                    <input type="checkbox" className="size-4 rounded border-line-strong accent-[var(--accent)]"
                      checked={row.required} onChange={(e) => update(index, { required: e.target.checked })} />
                    Required
                  </label>
                  <Button size="sm" variant="ghost" className="justify-self-start text-fg-3 hover:text-red-600 sm:justify-self-end"
                    icon={<TrashIcon className="size-4" />} aria-label={`Remove field ${row.name || index + 1}`}
                    onClick={() => setRows(rows.filter((_, i) => i !== index))}>
                    <span className="sm:sr-only">Remove</span>
                  </Button>
                </div>
                {(isSelect(row.type) || hasDefaultInput(row.type)) && (
                  <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">
                    {isSelect(row.type) && (
                      <div className="min-w-0">
                        <label htmlFor={`${ids}-options`} className={ROW_LABEL}>
                          Options <span className="font-normal text-fg-3">(comma separated)</span>
                        </label>
                        <Input id={`${ids}-options`} placeholder="Approve, Escalate" value={row.options}
                          onChange={(e) => update(index, { options: e.target.value })} />
                      </div>
                    )}
                    {hasDefaultInput(row.type) && (
                      <div className="min-w-0">
                        <label htmlFor={`${ids}-default`} className={ROW_LABEL}>
                          Default value <span className="font-normal text-fg-3">(optional)</span>
                        </label>
                        <DefaultInput id={`${ids}-default`} row={row}
                          onChange={(defaultText) => update(index, { defaultText })} />
                      </div>
                    )}
                  </div>
                )}
                {problem && (
                  <p id={`${ids}-problem`} role="alert" className="mt-2 text-xs text-red-600">
                    {problem}
                  </p>
                )}
              </div>
            );
          })}
          <Button size="sm" variant="ghost" icon={<PlusIcon className="size-3.5" />}
            onClick={() =>
              setRows([...rows, { name: "", type: "text", required: false, options: "", defaultText: "", kept: null }])
            }>
            Add field
          </Button>
          <p className="text-xs text-fg-3">
            Field names become template paths:{" "}
            <span className="break-all font-mono">{"{{nodes.<id>.output.fields.<name>}}"}</span>. Renaming a field does
            not change tasks that are already open.
          </p>
        </fieldset>
      </form>
      {submitted && problems.size > 0 && (
        <p role="alert" className="text-sm text-red-600">
          Fix the highlighted fields before saving.
        </p>
      )}
      {save.error && Object.keys(errors).length === 0 && <ErrorAlert error={save.error} />}
      {Object.keys(errors).some((k) => k === "fields") && <ErrorAlert error={save.error} />}
    </Modal>
  );
}

function DefaultInput({ id, row, onChange }: { id: string; row: FieldRow; onChange: (text: string) => void }) {
  if (row.type === "single_select") {
    return (
      <Select id={id} value={row.defaultText} onChange={(e) => onChange(e.target.value)}>
        <option value="">No default</option>
        {splitList(row.options).map((option) => (
          <option key={option} value={option}>
            {option}
          </option>
        ))}
      </Select>
    );
  }
  const type = row.type === "number" ? "number" : row.type === "date" ? "date" : "text";
  const placeholder = row.type === "multi_select" ? "Options selected by default" : "";
  return <Input id={id} type={type} placeholder={placeholder} value={row.defaultText} onChange={(e) => onChange(e.target.value)} />;
}

function DeleteDialog({ taskType, onClose }: { taskType: TaskType; onClose: () => void }) {
  const remove = useDeleteTaskType();
  return (
    <ConfirmDialog
      open
      danger
      title="Delete task form"
      message={
        <>
          Delete <strong className="font-medium text-fg">{taskType.name}</strong>? Task forms used by tasks or by a
          live workflow version cannot be deleted.
        </>
      }
      confirmLabel="Delete"
      loading={remove.isPending}
      error={remove.error}
      onClose={onClose}
      onConfirm={() => remove.mutate(taskType.id, { onSuccess: onClose })}
    />
  );
}
