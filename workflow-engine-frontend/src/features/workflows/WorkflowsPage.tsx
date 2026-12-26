import { useState, type FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";

import type { WorkflowSummary } from "../../api/types";
import {
  ArchiveIcon,
  DuplicateIcon,
  EditIcon,
  HistoryIcon,
  PlayIcon,
  PlusIcon,
  RestoreIcon,
  ArchitectIcon,
  TrashIcon,
  WorkflowIcon,
} from "../../components/icons";
import {
  Badge,
  Button,
  ButtonLink,
  Card,
  ConfirmDialog,
  EmptyState,
  ErrorAlert,
  ErrorState,
  Field,
  Input,
  LoadingState,
  Menu,
  Modal,
  Page,
  PageHeader,
  SearchInput,
  StatusBadge,
  Table,
  Tabs,
} from "../../components/ui";
import { fieldErrors, formatDateTime, timeAgo } from "../../lib/utils";
import {
  useArchiveWorkflow,
  useCreateWorkflow,
  useDeleteWorkflow,
  useDuplicateWorkflow,
  useRenameWorkflow,
  useRestoreWorkflow,
  useWorkflows,
} from "./api";
import { RunWorkflowDialog } from "./RunWorkflowDialog";

type Dialog =
  | { kind: "create" }
  | { kind: "rename"; workflow: WorkflowSummary }
  | { kind: "archive"; workflow: WorkflowSummary }
  | { kind: "restore"; workflow: WorkflowSummary }
  | { kind: "delete"; workflow: WorkflowSummary }
  | { kind: "run"; workflow: WorkflowSummary }
  | null;

type View = "active" | "archived";

export function WorkflowsPage() {
  const workflows = useWorkflows();
  const duplicate = useDuplicateWorkflow();
  const [params, setParams] = useSearchParams();
  const [dialog, setDialog] = useState<Dialog>(() => (params.get("new") ? { kind: "create" } : null));
  const [query, setQuery] = useState("");
  const view: View = params.get("view") === "archived" ? "archived" : "active";
  const close = () => setDialog(null);

  const all = workflows.data ?? [];
  const counts = { active: all.filter((w) => w.status === "active").length, archived: all.filter((w) => w.status === "archived").length };
  const needle = query.trim().toLowerCase();
  const shown = all.filter((w) => w.status === view && (!needle || w.name.toLowerCase().includes(needle)));

  return (
    <Page wide>
      <PageHeader
        title="Workflows"
        description="Design processes, publish versions, run them and follow every execution."
        actions={
          <>
            <ButtonLink to="/ai-architect" icon={<ArchitectIcon className="size-4" />}>
              Create with AI
            </ButtonLink>
            <Button variant="primary" icon={<PlusIcon className="size-4" />} onClick={() => setDialog({ kind: "create" })}>
              New workflow
            </Button>
          </>
        }
      />
      <ErrorAlert error={duplicate.error} />
      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <Tabs
          value={view}
          options={[
            { value: "active", label: `Active · ${counts.active}` },
            { value: "archived", label: `Archived · ${counts.archived}` },
          ]}
          onChange={(next) => setParams(next === "archived" ? { view: "archived" } : {}, { replace: true })}
        />
        <SearchInput label="Search workflows" placeholder="Search by name" value={query} onChange={setQuery} />
      </div>
      <Card padded={false}>
        {workflows.isPending ? (
          <LoadingState />
        ) : workflows.isError ? (
          <ErrorState error={workflows.error} onRetry={() => void workflows.refetch()} />
        ) : shown.length === 0 ? (
          needle ? (
            <EmptyState title="No matching workflows" description={`Nothing in ${view} workflows matches “${query}”.`} />
          ) : view === "archived" ? (
            <EmptyState icon={<ArchiveIcon />} title="No archived workflows" description="Archived workflows stop accepting runs and can be restored here." />
          ) : (
            <EmptyState
              icon={<WorkflowIcon />}
              title="No workflows yet"
              description="Create a workflow, design it on the canvas and publish it to start receiving requests."
              action={
                <Button variant="primary" icon={<PlusIcon className="size-4" />} onClick={() => setDialog({ kind: "create" })}>
                  New workflow
                </Button>
              }
            />
          )
        ) : (
          <Table head={["Workflow", "State", "Latest execution", "Executions", ""]}>
            {shown.map((workflow) => (
              <WorkflowRow
                key={workflow.id}
                workflow={workflow}
                duplicating={duplicate.isPending && duplicate.variables === workflow.id}
                onDialog={setDialog}
                onDuplicate={() => duplicate.mutate(workflow.id)}
              />
            ))}
          </Table>
        )}
      </Card>

      {dialog?.kind === "create" && <CreateDialog onClose={close} />}
      {dialog?.kind === "run" && <RunWorkflowDialog workflowId={dialog.workflow.id} onClose={close} />}
      {dialog?.kind === "rename" && <RenameDialog workflow={dialog.workflow} onClose={close} />}
      {dialog?.kind === "archive" && <ArchiveDialog workflow={dialog.workflow} onClose={close} />}
      {dialog?.kind === "restore" && <RestoreDialog workflow={dialog.workflow} onClose={close} />}
      {dialog?.kind === "delete" && <DeleteDialog workflow={dialog.workflow} onClose={close} />}
    </Page>
  );
}

function WorkflowRow({
  workflow,
  duplicating,
  onDialog,
  onDuplicate,
}: {
  workflow: WorkflowSummary;
  duplicating: boolean;
  onDialog: (dialog: Dialog) => void;
  onDuplicate: () => void;
}) {
  const archived = workflow.status === "archived";
  const runs = workflow.runs;
  return (
    <tr>
      <td className="max-w-80 px-4 py-2.5">
        <Link to={`/workflows/${workflow.id}`} className="block truncate font-medium text-fg hover:text-accent">
          {workflow.name}
        </Link>
        <span className="text-xs text-fg-3" title={formatDateTime(workflow.updated_at)}>
          Updated {timeAgo(workflow.updated_at)}
        </span>
      </td>
      <td className="px-4 py-2.5 whitespace-nowrap">
        {archived ? (
          <Badge>Archived{workflow.live_version_no ? ` · v${workflow.live_version_no}` : ""}</Badge>
        ) : workflow.live_version_no ? (
          <Badge tone="green">Published · v{workflow.live_version_no}</Badge>
        ) : (
          <Badge tone="amber">Draft only</Badge>
        )}
      </td>
      <td className="px-4 py-2.5 whitespace-nowrap">
        {workflow.last_run ? (
          <Link to={`/runs/${workflow.last_run.id}`} className="inline-flex items-center gap-2 hover:underline">
            <StatusBadge status={workflow.last_run.status} />
            <span className="text-xs text-fg-3">{timeAgo(workflow.last_run.created_at)}</span>
          </Link>
        ) : (
          <span className="text-xs text-fg-3">Never run</span>
        )}
      </td>
      <td className="px-4 py-2.5 text-xs whitespace-nowrap text-fg-3 tabular-nums">
        {runs && runs.total > 0 ? (
          <>
            <span className="text-fg-2">{runs.total} total</span>
            {runs.failed > 0 && <span className="text-red-600"> · {runs.failed} failed</span>}
            {runs.paused > 0 && <span className="text-amber-700"> · {runs.paused} paused</span>}
          </>
        ) : (
          "—"
        )}
      </td>
      <td className="px-4 py-2.5">
        <div className="flex items-center justify-end gap-1">
          {archived ? (
            <Button size="sm" icon={<RestoreIcon className="size-3.5" />} onClick={() => onDialog({ kind: "restore", workflow })}>
              Restore
            </Button>
          ) : (
            <Button
              size="sm"
              variant="ghost"
              icon={<PlayIcon className="size-3.5 text-accent" />}
              aria-label={`Run ${workflow.name}`}
              title={workflow.live_version_no ? `Run published version v${workflow.live_version_no}` : "Publish a version before running"}
              disabled={!workflow.live_version_no}
              onClick={() => onDialog({ kind: "run", workflow })}
            >
              Run
            </Button>
          )}
          <ButtonLink
            to={`/workflows/${workflow.id}/runs`}
            size="sm"
            variant="ghost"
            icon={<HistoryIcon className="size-3.5" />}
            aria-label={`Run history of ${workflow.name}`}
          >
            <span className="hidden lg:inline">History</span>
          </ButtonLink>
          <ButtonLink to={`/workflows/${workflow.id}`} size="sm" aria-label={`Open ${workflow.name} in the builder`}>
            Open
          </ButtonLink>
          <Menu
            label={`More actions for ${workflow.name}`}
            items={[
              { label: "Rename", icon: <EditIcon />, onSelect: () => onDialog({ kind: "rename", workflow }) },
              { label: duplicating ? "Duplicating…" : "Duplicate", icon: <DuplicateIcon />, disabled: duplicating, onSelect: onDuplicate },
              archived
                ? { label: "Restore", icon: <RestoreIcon />, onSelect: () => onDialog({ kind: "restore", workflow }) }
                : { label: "Archive", icon: <ArchiveIcon />, onSelect: () => onDialog({ kind: "archive", workflow }) },
              { label: "Delete", icon: <TrashIcon />, danger: true, onSelect: () => onDialog({ kind: "delete", workflow }) },
            ]}
          />
        </div>
      </td>
    </tr>
  );
}

function NameDialog({
  title,
  initial,
  submitLabel,
  pending,
  error,
  onSubmit,
  onClose,
}: {
  title: string;
  initial: string;
  submitLabel: string;
  pending: boolean;
  error: unknown;
  onSubmit: (name: string) => void;
  onClose: () => void;
}) {
  const [name, setName] = useState(initial);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    onSubmit(name.trim());
  };
  return (
    <Modal
      open
      title={title}
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" type="submit" form="workflow-name" loading={pending}>
            {submitLabel}
          </Button>
        </>
      }
    >
      <form id="workflow-name" onSubmit={submit}>
        <Field label="Name" required error={fieldErrors(error).name}>
          {(id) => <Input id={id} autoFocus required maxLength={200} value={name} onChange={(e) => setName(e.target.value)} />}
        </Field>
      </form>
      {!fieldErrors(error).name && <ErrorAlert error={error} />}
    </Modal>
  );
}

function CreateDialog({ onClose }: { onClose: () => void }) {
  const create = useCreateWorkflow();
  const navigate = useNavigate();
  return (
    <NameDialog
      title="New workflow"
      initial=""
      submitLabel="Create and open"
      pending={create.isPending}
      error={create.error}
      onClose={onClose}
      onSubmit={(name) => create.mutate(name, { onSuccess: (workflow) => void navigate(`/workflows/${workflow.id}`) })}
    />
  );
}

function RenameDialog({ workflow, onClose }: { workflow: WorkflowSummary; onClose: () => void }) {
  const rename = useRenameWorkflow();
  return (
    <NameDialog
      title="Rename workflow"
      initial={workflow.name}
      submitLabel="Save"
      pending={rename.isPending}
      error={rename.error}
      onClose={onClose}
      onSubmit={(name) => rename.mutate({ id: workflow.id, name }, { onSuccess: onClose })}
    />
  );
}

function ArchiveDialog({ workflow, onClose }: { workflow: WorkflowSummary; onClose: () => void }) {
  const archive = useArchiveWorkflow();
  return (
    <ConfirmDialog
      open
      title="Archive workflow"
      message={
        <>
          <strong className="font-medium text-fg">{workflow.name}</strong> will stop accepting triggers. Runs
          already in progress finish normally.
        </>
      }
      confirmLabel="Archive"
      loading={archive.isPending}
      error={archive.error}
      onClose={onClose}
      onConfirm={() => archive.mutate(workflow.id, { onSuccess: onClose })}
    />
  );
}

function RestoreDialog({ workflow, onClose }: { workflow: WorkflowSummary; onClose: () => void }) {
  const restore = useRestoreWorkflow();
  return (
    <ConfirmDialog
      open
      title="Restore workflow"
      message={
        workflow.live_version_no ? (
          <div className="space-y-2">
            <p>
              <strong className="font-medium text-fg">{workflow.name}</strong> becomes active again and runs version
              v{workflow.live_version_no}, the version that was live when it was archived.
            </p>
            <p className="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-amber-900">
              Its start URL will accept requests again. Any system that still has the URL can start runs immediately.
            </p>
          </div>
        ) : (
          <>
            <strong className="font-medium text-fg">{workflow.name}</strong> becomes active again. It was never
            published, so it cannot run until you publish a version.
          </>
        )
      }
      confirmLabel="Restore"
      loading={restore.isPending}
      error={restore.error}
      onClose={onClose}
      onConfirm={() => restore.mutate(workflow.id, { onSuccess: onClose })}
    />
  );
}

function DeleteDialog({ workflow, onClose }: { workflow: WorkflowSummary; onClose: () => void }) {
  const remove = useDeleteWorkflow();
  return (
    <ConfirmDialog
      open
      danger
      title="Delete workflow"
      message={
        <>
          Delete <strong className="font-medium text-fg">{workflow.name}</strong>, its versions and run history?
          This cannot be undone. Workflows with active runs cannot be deleted.
        </>
      }
      confirmLabel="Delete"
      loading={remove.isPending}
      error={remove.error}
      onClose={onClose}
      onConfirm={() => remove.mutate(workflow.id, { onSuccess: onClose })}
    />
  );
}
