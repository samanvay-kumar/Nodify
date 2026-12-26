import { useState, type FormEvent } from "react";
import { Link } from "react-router";

import type { Role, TaskSummary, User } from "../../api/types";
import { PlusIcon } from "../../components/icons";
import {
  Badge,
  Button,
  Card,
  ConfirmDialog,
  ErrorAlert,
  ErrorState,
  Field,
  Input,
  LoadingState,
  Modal,
  Page,
  PageHeader,
  Select,
  Table,
} from "../../components/ui";
import { fieldErrors, formatDateTime } from "../../lib/utils";
import { useTenantUser } from "../auth/api";
import { useNeedsReassignment, useReassignTask } from "../tasks/api";
import { useCreateUser, useDeactivateUser, useUpdateUser, useUsers } from "./api";

type Dialog = { kind: "create" } | { kind: "edit"; user: User } | { kind: "deactivate"; user: User } | null;

export function UsersPage() {
  const me = useTenantUser();
  const users = useUsers();
  const [dialog, setDialog] = useState<Dialog>(null);
  const close = () => setDialog(null);

  return (
    <Page>
      <PageHeader
        title="Users"
        description="People in your organisation and the tasks that need a new assignee."
        actions={
          <Button variant="primary" icon={<PlusIcon className="size-4" />} onClick={() => setDialog({ kind: "create" })}>
            Add user
          </Button>
        }
      />
      <NeedsReassignment users={users.data ?? []} />
      <Card padded={false}>
        {users.isPending ? (
          <LoadingState />
        ) : users.isError ? (
          <ErrorState error={users.error} onRetry={() => void users.refetch()} />
        ) : (
          <Table head={["Name", "Email", "Role", "Status", "Added", ""]}>
            {users.data.map((user) => (
              <tr key={user.id} className="hover:bg-subtle/60">
                <td className="px-4 py-3 font-medium text-fg">
                  {user.name}
                  {user.id === me.id && <span className="ml-2 text-xs font-normal text-fg-4">(you)</span>}
                </td>
                <td className="px-4 py-3 text-fg-2">{user.email}</td>
                <td className="px-4 py-3">
                  <Badge tone={user.role === "admin" ? "accent" : "gray"}>{user.role}</Badge>
                </td>
                <td className="px-4 py-3">
                  <Badge tone={user.is_active ? "green" : "red"}>{user.is_active ? "active" : "inactive"}</Badge>
                </td>
                <td className="px-4 py-3 text-fg-3">{formatDateTime(user.created_at)}</td>
                <td className="px-4 py-3">
                  <div className="flex justify-end gap-1">
                    <Button size="sm" variant="ghost" onClick={() => setDialog({ kind: "edit", user })}>
                      Edit
                    </Button>
                    {user.is_active && user.id !== me.id && (
                      <Button
                        size="sm"
                        variant="ghost"
                        className="text-red-600 hover:bg-red-50 hover:text-red-700"
                        onClick={() => setDialog({ kind: "deactivate", user })}
                      >
                        Deactivate
                      </Button>
                    )}
                  </div>
                </td>
              </tr>
            ))}
          </Table>
        )}
      </Card>
      {dialog?.kind === "create" && <UserDialog onClose={close} />}
      {dialog?.kind === "edit" && <UserDialog user={dialog.user} self={dialog.user.id === me.id} onClose={close} />}
      {dialog?.kind === "deactivate" && <DeactivateDialog user={dialog.user} onClose={close} />}
    </Page>
  );
}

function NeedsReassignment({ users }: { users: User[] }) {
  const tasks = useNeedsReassignment();
  if (!tasks.data?.length) return null;
  return (
    <Card title={`Needs reassignment · ${tasks.data.length}`} className="mb-6 border-amber-200" padded={false}>
      <p className="px-4 pt-3 text-sm text-fg-3">These open tasks are assigned to deactivated users.</p>
      <ul className="divide-y divide-line">
        {tasks.data.map((task) => (
          <ReassignRow key={task.id} task={task} users={users.filter((u) => u.is_active)} />
        ))}
      </ul>
    </Card>
  );
}

function ReassignRow({ task, users }: { task: TaskSummary; users: User[] }) {
  const reassign = useReassignTask();
  const [assignee, setAssignee] = useState("");
  return (
    <li className="flex flex-wrap items-center gap-3 px-4 py-3">
      <div className="min-w-0 flex-1">
        <Link to={`/tasks/${task.id}`} className="font-medium text-fg hover:text-accent">
          {task.title}
        </Link>
        <p className="text-xs text-fg-3">
          Assigned to {task.assignee_name} (inactive) · {formatDateTime(task.created_at)}
        </p>
        {reassign.isError && <ErrorAlert error={reassign.error} />}
      </div>
      <Select aria-label="New assignee" className="w-56" value={assignee} onChange={(e) => setAssignee(e.target.value)}>
        <option value="">Choose a new assignee…</option>
        {users.map((u) => (
          <option key={u.id} value={u.id}>
            {u.name}
          </option>
        ))}
      </Select>
      <Button
        variant="primary"
        size="sm"
        disabled={!assignee}
        loading={reassign.isPending}
        onClick={() => reassign.mutate({ taskId: task.id, assigneeId: assignee })}
      >
        Reassign
      </Button>
    </li>
  );
}

function UserDialog({ user, self = false, onClose }: { user?: User; self?: boolean; onClose: () => void }) {
  const create = useCreateUser();
  const update = useUpdateUser();
  const mutation = user ? update : create;
  const [form, setForm] = useState({
    email: user?.email ?? "",
    name: user?.name ?? "",
    role: (user?.role ?? "member") as Role,
    password: "",
  });
  const errors = fieldErrors(mutation.error);
  const otherError = mutation.error && Object.keys(errors).length === 0 ? mutation.error : null;

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (user) {
      update.mutate(
        {
          id: user.id,
          body: {
            name: form.name,
            ...(self ? {} : { role: form.role }),
            ...(form.password ? { password: form.password } : {}),
          },
        },
        { onSuccess: onClose },
      );
    } else {
      create.mutate(form, { onSuccess: onClose });
    }
  };

  return (
    <Modal
      open
      title={user ? `Edit ${user.name}` : "Add user"}
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" form="user-form" variant="primary" loading={mutation.isPending}>
            {user ? "Save" : "Add user"}
          </Button>
        </>
      }
    >
      <form id="user-form" onSubmit={submit} className="space-y-4">
        {!user && (
          <Field label="Email" required error={errors.email}>
            {(id) => (
              <Input id={id} type="email" required value={form.email} invalid={!!errors.email}
                onChange={(e) => setForm({ ...form, email: e.target.value })} />
            )}
          </Field>
        )}
        <Field label="Name" required error={errors.name}>
          {(id) => (
            <Input id={id} required value={form.name} invalid={!!errors.name}
              onChange={(e) => setForm({ ...form, name: e.target.value })} />
          )}
        </Field>
        <Field label="Role" error={errors.role} hint={self ? "You cannot change your own role." : undefined}>
          {(id) => (
            <Select id={id} value={form.role} disabled={self} onChange={(e) => setForm({ ...form, role: e.target.value as Role })}>
              <option value="member">Member: completes assigned tasks</option>
              <option value="admin">Admin: manages workflows and the organisation</option>
            </Select>
          )}
        </Field>
        <Field
          label={user ? "New password" : "Password"}
          required={!user}
          error={errors.password}
          hint={user ? "Leave empty to keep the current password." : "At least 8 characters."}
        >
          {(id) => (
            <Input id={id} type="password" autoComplete="new-password" required={!user} minLength={8}
              value={form.password} invalid={!!errors.password}
              onChange={(e) => setForm({ ...form, password: e.target.value })} />
          )}
        </Field>
      </form>
      <ErrorAlert error={otherError} />
    </Modal>
  );
}

function DeactivateDialog({ user, onClose }: { user: User; onClose: () => void }) {
  const deactivate = useDeactivateUser();
  return (
    <ConfirmDialog
      open
      danger
      title="Deactivate user"
      message={
        <>
          <strong className="font-medium text-fg">{user.name}</strong> will no longer be able to sign in. Their open
          tasks will be listed under “Needs reassignment”.
        </>
      }
      confirmLabel="Deactivate"
      loading={deactivate.isPending}
      error={deactivate.error}
      onClose={onClose}
      onConfirm={() => deactivate.mutate(user.id, { onSuccess: onClose })}
    />
  );
}
