import { useState } from "react";

import type { AuditEntry } from "../../api/types";
import {
  Badge,
  Card,
  EmptyState,
  ErrorState,
  Field,
  Input,
  JsonView,
  LoadingState,
  Page,
  PageHeader,
  Pagination,
  Select,
  Table,
} from "../../components/ui";
import { formatDateTime } from "../../lib/utils";
import { useAuditLogs, useUsers, type AuditFilters } from "./api";

const ENTITIES = ["tenant", "user", "task_type", "workflow", "workflow_version", "workflow_run", "node_run", "task", "file"];
const ACTORS = ["user", "platform_admin", "trigger", "worker"];
const ACTION_TONES = { create: "green", update: "accent", delete: "red" } as const;

export function AuditPage() {
  const [filters, setFilters] = useState<AuditFilters>({ entity: "", actor_type: "", from: "", to: "" });
  const [page, setPage] = useState(1);
  const audit = useAuditLogs(filters, page);
  const users = useUsers();
  const setFilter = (patch: Partial<AuditFilters>) => {
    setFilters({ ...filters, ...patch });
    setPage(1);
  };

  const actorName = (entry: AuditEntry) => {
    if (entry.actor_type === "user") return users.data?.find((u) => u.id === entry.actor_id)?.name ?? "User";
    return entry.actor_type.replace("_", " ");
  };

  return (
    <Page wide>
      <PageHeader title="Audit log" description="Every change to your organisation's data, with who made it." />
      <Card className="mb-4">
        <div className="grid gap-3 sm:grid-cols-4">
          <Field label="Entity">
            {(id) => (
              <Select id={id} value={filters.entity} onChange={(e) => setFilter({ entity: e.target.value })}>
                <option value="">All entities</option>
                {ENTITIES.map((e) => (
                  <option key={e}>{e}</option>
                ))}
              </Select>
            )}
          </Field>
          <Field label="Actor">
            {(id) => (
              <Select id={id} value={filters.actor_type} onChange={(e) => setFilter({ actor_type: e.target.value })}>
                <option value="">All actors</option>
                {ACTORS.map((a) => (
                  <option key={a} value={a}>
                    {a.replace("_", " ")}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <Field label="From">
            {(id) => <Input id={id} type="datetime-local" value={filters.from} onChange={(e) => setFilter({ from: e.target.value })} />}
          </Field>
          <Field label="To">
            {(id) => <Input id={id} type="datetime-local" value={filters.to} onChange={(e) => setFilter({ to: e.target.value })} />}
          </Field>
        </div>
      </Card>
      <Card padded={false}>
        {audit.isPending ? (
          <LoadingState />
        ) : audit.isError ? (
          <ErrorState error={audit.error} onRetry={() => void audit.refetch()} />
        ) : audit.data.items.length === 0 ? (
          <EmptyState title="No matching entries" />
        ) : (
          <>
            <Table head={["When", "Actor", "Action", "Entity", "Changes"]}>
              {audit.data.items.map((entry) => (
                <AuditRow key={entry.id} entry={entry} actor={actorName(entry)} />
              ))}
            </Table>
            <Pagination page={page} pageSize={audit.data.page_size} total={audit.data.total} onChange={setPage} />
          </>
        )}
      </Card>
    </Page>
  );
}

function AuditRow({ entry, actor }: { entry: AuditEntry; actor: string }) {
  const [open, setOpen] = useState(false);
  const changed = Object.keys(entry.changes ?? {});
  return (
    <>
      <tr className="align-top hover:bg-subtle/60">
        <td className="px-4 py-3 whitespace-nowrap text-fg-3">{formatDateTime(entry.created_at)}</td>
        <td className="px-4 py-3 text-fg-2 capitalize">{actor}</td>
        <td className="px-4 py-3">
          <Badge tone={ACTION_TONES[entry.action]}>{entry.action}</Badge>
        </td>
        <td className="px-4 py-3">
          <span className="text-fg">{entry.entity}</span>
          {entry.entity_id && <span className="ml-1.5 font-mono text-xs text-fg-4">{entry.entity_id.slice(0, 8)}</span>}
        </td>
        <td className="px-4 py-3">
          {changed.length ? (
            <button type="button" className="text-left text-xs text-accent hover:underline" onClick={() => setOpen(!open)}
              aria-expanded={open}>
              {changed.slice(0, 4).join(", ")}
              {changed.length > 4 && ` +${changed.length - 4}`}
            </button>
          ) : (
            <span className="text-fg-4">—</span>
          )}
        </td>
      </tr>
      {open && (
        <tr>
          <td colSpan={5} className="bg-subtle/50 px-4 pb-4">
            <JsonView value={entry.changes} />
          </td>
        </tr>
      )}
    </>
  );
}
