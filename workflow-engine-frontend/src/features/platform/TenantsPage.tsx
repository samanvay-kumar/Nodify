import { useState, type FormEvent } from "react";

import type { Tenant } from "../../api/types";
import { PlusIcon } from "../../components/icons";
import { TimezoneSelect } from "../../components/TimezoneSelect";
import {
  Alert,
  Button,
  Card,
  EmptyState,
  ErrorAlert,
  ErrorState,
  Field,
  Input,
  LoadingState,
  Modal,
  Page,
  PageHeader,
  StatusBadge,
  Table,
} from "../../components/ui";
import { browserTimezone, fieldErrors, formatDateTime } from "../../lib/utils";
import { useCreateTenant, useDeleteTenant, useSetTenantStatus, useTenants } from "./api";

type Dialog = { kind: "create" } | { kind: "delete"; tenant: Tenant } | null;

export function TenantsPage() {
  const tenants = useTenants();
  const setStatus = useSetTenantStatus();
  const [dialog, setDialog] = useState<Dialog>(null);
  const close = () => setDialog(null);

  return (
    <Page>
      <PageHeader
        title="Organisations"
        description="Each organisation's workflows and data are kept separate from every other organisation."
        actions={
          <Button variant="primary" icon={<PlusIcon className="size-4" />} onClick={() => setDialog({ kind: "create" })}>
            New tenant
          </Button>
        }
      />
      <ErrorAlert error={setStatus.error} />
      <Card padded={false} className="mt-2">
        {tenants.isPending ? (
          <LoadingState />
        ) : tenants.isError ? (
          <ErrorState error={tenants.error} onRetry={() => void tenants.refetch()} />
        ) : tenants.data.length === 0 ? (
          <EmptyState title="No tenants" description="Create the first organisation and its admin." />
        ) : (
          <Table head={["Organisation", "Status", "Time zone", "Rate limit", "Created", ""]}>
            {tenants.data.map((tenant) => (
              <tr key={tenant.id} className="hover:bg-subtle/60">
                <td className="px-4 py-3">
                  <p className="font-medium text-fg">{tenant.name}</p>
                  <p className="font-mono text-xs text-fg-4">{tenant.id}</p>
                </td>
                <td className="px-4 py-3">
                  <StatusBadge status={tenant.status} />
                </td>
                <td className="px-4 py-3 text-fg-2">{tenant.timezone}</td>
                <td className="px-4 py-3 text-fg-2">{tenant.rate_limit_per_min}/min</td>
                <td className="px-4 py-3 text-fg-3">{formatDateTime(tenant.created_at)}</td>
                <td className="px-4 py-3">
                  <div className="flex justify-end gap-1">
                    <Button
                      size="sm"
                      variant="ghost"
                      loading={setStatus.isPending && setStatus.variables.id === tenant.id}
                      onClick={() =>
                        setStatus.mutate({ id: tenant.id, action: tenant.status === "active" ? "suspend" : "activate" })
                      }
                    >
                      {tenant.status === "active" ? "Suspend" : "Activate"}
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      className="text-red-600 hover:bg-red-50 hover:text-red-700"
                      onClick={() => setDialog({ kind: "delete", tenant })}
                    >
                      Delete
                    </Button>
                  </div>
                </td>
              </tr>
            ))}
          </Table>
        )}
      </Card>
      {dialog?.kind === "create" && <CreateTenantDialog onClose={close} />}
      {dialog?.kind === "delete" && <DeleteTenantDialog tenant={dialog.tenant} onClose={close} />}
    </Page>
  );
}

function CreateTenantDialog({ onClose }: { onClose: () => void }) {
  const create = useCreateTenant();
  const [form, setForm] = useState(() => ({ name: "", timezone: browserTimezone(), email: "", adminName: "", password: "" }));
  const errors = fieldErrors(create.error);
  const set = (patch: Partial<typeof form>) => setForm({ ...form, ...patch });

  const submit = (event: FormEvent) => {
    event.preventDefault();
    create.mutate(
      {
        name: form.name,
        timezone: form.timezone,
        admin: { email: form.email, name: form.adminName, password: form.password },
      },
      { onSuccess: onClose },
    );
  };

  return (
    <Modal
      open
      title="New tenant"
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" form="tenant-form" variant="primary" loading={create.isPending}>
            Create tenant
          </Button>
        </>
      }
    >
      <form id="tenant-form" onSubmit={submit} className="space-y-4">
        <Field label="Organisation name" required error={errors.name}>
          {(id) => <Input id={id} required value={form.name} onChange={(e) => set({ name: e.target.value })} />}
        </Field>
        <Field label="Time zone" error={errors.timezone} hint="Defaults to this browser's time zone. Search by city, country or zone.">
          {(id) => <TimezoneSelect id={id} value={form.timezone} invalid={!!errors.timezone} onChange={(timezone) => set({ timezone })} />}
        </Field>
        <p className="border-t border-line pt-4 text-xs font-semibold tracking-wide text-fg-3 uppercase">
          First admin
        </p>
        <Field label="Email" required error={errors["admin.email"]}>
          {(id) => <Input id={id} type="email" required value={form.email} onChange={(e) => set({ email: e.target.value })} />}
        </Field>
        <Field label="Name" required error={errors["admin.name"]}>
          {(id) => <Input id={id} required value={form.adminName} onChange={(e) => set({ adminName: e.target.value })} />}
        </Field>
        <Field label="Password" required error={errors["admin.password"]} hint="At least 8 characters.">
          {(id) => (
            <Input id={id} type="password" autoComplete="new-password" required minLength={8} value={form.password}
              onChange={(e) => set({ password: e.target.value })} />
          )}
        </Field>
      </form>
      {Object.keys(errors).length === 0 && <ErrorAlert error={create.error} />}
    </Modal>
  );
}

function DeleteTenantDialog({ tenant, onClose }: { tenant: Tenant; onClose: () => void }) {
  const remove = useDeleteTenant();
  const [typed, setTyped] = useState("");
  return (
    <Modal
      open
      title="Delete tenant"
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            variant="danger"
            disabled={typed !== tenant.name}
            loading={remove.isPending}
            onClick={() => remove.mutate(tenant.id, { onSuccess: onClose })}
          >
            Delete permanently
          </Button>
        </>
      }
    >
      <Alert>
        This deletes <strong>{tenant.name}</strong> with all its users, workflows, runs, tasks, files and audit history.
        It cannot be undone.
      </Alert>
      <Field label={`Type “${tenant.name}” to confirm`}>
        {(id) => <Input id={id} value={typed} onChange={(e) => setTyped(e.target.value)} />}
      </Field>
      <ErrorAlert error={remove.error} />
    </Modal>
  );
}
