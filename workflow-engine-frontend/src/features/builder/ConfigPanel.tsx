// The builder's right-hand panel: node configuration, connection details or the workflow overview.
// It opens only when something is selected or the overview is requested.
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router";

import type {
  GraphIssue,
  GraphNode,
  Rule,
  RuleGroup,
  TaskConfig,
  WebhookConfig,
  WorkflowDetail,
} from "../../api/types";
import { AlertIcon, CloseIcon, PlusIcon, TrashIcon, VariableIcon } from "../../components/icons";
import {
  Alert,
  Badge,
  Button,
  CopyButton,
  Disclosure,
  Field,
  Input,
  Select,
  Tabs,
  Textarea,
} from "../../components/ui";
import { classNames } from "../../lib/utils";
import { useUsers } from "../admin/api";
import { useTaskTypes } from "../tasks/api";
import { TaskFormPreview } from "../tasks/TaskReview";
import {
  branchLabel,
  friendlyIssue,
  HTTP_METHODS,
  issueFieldKey,
  NODE_META,
  OPERATORS,
  type FlowEdge,
  type Variable,
} from "./graph";
import { NODE_ICONS } from "./WorkflowNode";

// --- Panel shell ---------------------------------------------------------------------------

function PanelHeader({ title, subtitle, icon, onClose }: { title: string; subtitle?: string; icon?: ReactNode; onClose: () => void }) {
  return (
    <header className="sticky top-0 z-10 flex items-start gap-2.5 border-b border-line bg-surface px-4 py-3">
      {icon}
      <div className="min-w-0 flex-1">
        <h2 className="truncate text-sm font-semibold text-fg">{title}</h2>
        {subtitle && <p className="text-xs text-fg-3">{subtitle}</p>}
      </div>
      <button type="button" onClick={onClose} aria-label="Close panel" className="rounded-md p-1 text-fg-4 hover:bg-muted hover:text-fg">
        <CloseIcon className="size-4" />
      </button>
    </header>
  );
}

function Section({ title, description, children }: { title: string; description?: ReactNode; children: ReactNode }) {
  return (
    <section className="space-y-3 border-b border-line px-4 py-4 last:border-b-0">
      <div>
        <h3 className="text-xs font-semibold text-fg">{title}</h3>
        {description && <p className="mt-0.5 text-xs text-fg-3">{description}</p>}
      </div>
      {children}
    </section>
  );
}

/** What happens on each outgoing branch, in plain words. */
function Branches({ items }: { items: [handle: string, meaning: string][] }) {
  return (
    <ul className="space-y-1.5 text-xs text-fg-2">
      {items.map(([handle, meaning]) => (
        <li key={handle} className="flex gap-2">
          <Badge tone={handle === "false" || handle === "failure" || handle === "reject" ? "red" : "green"}>
            {branchLabel(handle)}
          </Badge>
          <span className="pt-0.5">{meaning}</span>
        </li>
      ))}
    </ul>
  );
}

export function IssueList({
  issues,
  nodeLabel,
  onSelect,
}: {
  issues: GraphIssue[];
  nodeLabel?: (nodeId: string) => string;
  onSelect?: (issue: GraphIssue) => void;
}) {
  return (
    <ul className="space-y-1.5">
      {issues.map((issue, index) => (
        <li key={index}>
          <button
            type="button"
            disabled={!onSelect}
            onClick={() => onSelect?.(issue)}
            className="flex w-full items-start gap-2 rounded-md border border-red-200 bg-red-50 px-2.5 py-2 text-left text-xs text-red-800 enabled:hover:bg-red-100"
          >
            <AlertIcon className="mt-px size-3.5 shrink-0" />
            <span>
              {issue.node_id && nodeLabel && <span className="font-semibold">{nodeLabel(issue.node_id)}: </span>}
              {friendlyIssue(issue, nodeLabel)}
            </span>
          </button>
        </li>
      ))}
    </ul>
  );
}

// --- Variables -----------------------------------------------------------------------------

/** A menu of the data available to this step; picking one inserts its `{{path}}`. */
function VariablePicker({ variables, onPick }: { variables: Variable[]; onPick: (template: string) => void }) {
  const [open, setOpen] = useState(false);
  const [custom, setCustom] = useState("");
  const root = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const close = (event: MouseEvent) => {
      if (!root.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [open]);

  const pick = (path: string) => {
    onPick(`{{${path}}}`);
    setOpen(false);
    setCustom("");
  };
  const groups = [...new Set(variables.map((v) => v.source))];

  return (
    <div ref={root} className="relative shrink-0">
      <button
        type="button"
        aria-label="Insert a variable"
        aria-haspopup="menu"
        aria-expanded={open}
        title="Insert data from the request or an earlier step"
        onClick={() => setOpen(!open)}
        className="flex h-9 items-center rounded-md border border-line-strong bg-surface px-2 text-fg-3 hover:bg-subtle hover:text-accent"
      >
        <VariableIcon className="size-4" />
      </button>
      {open && (
        <div
          role="menu"
          onKeyDown={(e) => e.key === "Escape" && setOpen(false)}
          className="absolute right-0 z-30 mt-1 max-h-80 w-64 overflow-y-auto rounded-lg border border-line bg-surface p-1 shadow-xl"
        >
          {groups.map((group) => (
            <div key={group} className="py-1">
              <p className="px-2 pb-1 text-[10px] font-semibold tracking-wide text-fg-4 uppercase">{group}</p>
              {variables
                .filter((v) => v.source === group)
                .map((v) => (
                  <button
                    key={v.path}
                    type="button"
                    role="menuitem"
                    onClick={() => pick(v.path)}
                    className="block w-full truncate rounded px-2 py-1 text-left font-mono text-xs text-fg-2 hover:bg-muted hover:text-fg"
                  >
                    {v.label}
                  </button>
                ))}
            </div>
          ))}
          <form
            className="border-t border-line p-2"
            onSubmit={(e) => {
              e.preventDefault();
              if (custom.trim()) pick(`trigger.payload.${custom.trim()}`);
            }}
          >
            <label className="text-[11px] text-fg-3">
              Another request field
              <div className="mt-1 flex gap-1">
                <Input placeholder="e.g. customer.email" className="h-8 py-1 font-mono text-xs" value={custom} onChange={(e) => setCustom(e.target.value)} />
                <Button size="sm" type="submit">
                  Add
                </Button>
              </div>
            </label>
          </form>
        </div>
      )}
    </div>
  );
}

/** A text input whose variable menu inserts at the cursor. */
function TemplateInput({
  value,
  onChange,
  variables,
  field,
  placeholder,
  label,
  id,
  mono = true,
  multiline = false,
}: {
  value: string;
  onChange: (value: string) => void;
  variables: Variable[];
  field: string;
  placeholder?: string;
  label?: string;
  id?: string;
  mono?: boolean;
  /** Wraps long text over several lines instead of scrolling it sideways. */
  multiline?: boolean;
}) {
  const input = useRef<HTMLInputElement & HTMLTextAreaElement>(null);
  const insert = (template: string) => {
    const el = input.current;
    const at = el?.selectionStart ?? value.length;
    const end = el?.selectionEnd ?? value.length;
    onChange(value.slice(0, at) + template + value.slice(end));
    requestAnimationFrame(() => el?.focus());
  };
  const shared = {
    id,
    "aria-label": label,
    "data-field": field,
    placeholder,
    className: classNames("min-w-0", mono && "font-mono text-xs", multiline && "resize-y leading-5"),
    value,
  };
  return (
    <div className="flex items-start gap-1.5">
      {multiline ? (
        <Textarea ref={input} rows={2} {...shared} onChange={(e) => onChange(e.target.value)} />
      ) : (
        <Input ref={input} {...shared} onChange={(e) => onChange(e.target.value)} />
      )}
      <VariablePicker variables={variables} onPick={insert} />
    </div>
  );
}

// --- Workflow overview -------------------------------------------------------------------

export function WorkflowOverview({
  workflow,
  webhookUrl,
  issues,
  nodeLabel,
  onSelectIssue,
  onClose,
}: {
  workflow: WorkflowDetail;
  webhookUrl: string;
  issues: GraphIssue[];
  nodeLabel: (nodeId: string) => string;
  onSelectIssue: (issue: GraphIssue) => void;
  onClose: () => void;
}) {
  return (
    <>
      <PanelHeader title="Workflow details" subtitle={workflow.name} onClose={onClose} />
      <Section
        title={issues.length ? `${issues.length} problem${issues.length === 1 ? "" : "s"} to fix` : "Problems"}
        description={issues.length ? "Select a problem to jump to the step and field." : undefined}
      >
        {issues.length ? (
          <IssueList issues={issues} nodeLabel={nodeLabel} onSelect={onSelectIssue} />
        ) : (
          <p className="text-xs text-fg-3">None found in the last check. Save or check the draft to update this list.</p>
        )}
      </Section>
      <TriggerDetails workflow={workflow} webhookUrl={webhookUrl} />
      <Section title="Building a workflow">
        <ol className="list-decimal space-y-1 pl-4 text-xs text-fg-2">
          <li>Use <strong>Add step</strong> next to an output to add what happens next.</li>
          <li>Select a step to configure it. Steps with a red badge need attention.</li>
          <li>Save the draft as you go, then publish to make it live.</li>
          <li>The run follows the connections, never the position on screen.</li>
        </ol>
      </Section>
    </>
  );
}

function TriggerDetails({ workflow, webhookUrl }: { workflow: WorkflowDetail; webhookUrl: string }) {
  return (
    <Section title="Start URL" description="Another system starts a run by sending a JSON request to this address.">
      {workflow.status === "archived" ? (
        <Alert tone="amber">This workflow is archived, so the URL refuses new requests.</Alert>
      ) : workflow.live_version_no ? (
        <Alert tone="green">
          Version {workflow.live_version_no} is live and receives requests. Draft changes apply only after you publish.
        </Alert>
      ) : (
        <Alert tone="amber">Not published yet: the URL refuses requests until you publish.</Alert>
      )}
      <p className="rounded-md border border-line bg-subtle p-2 font-mono text-[11px] break-all text-fg-2">{webhookUrl}</p>
      <CopyButton value={webhookUrl} label="Copy URL" />
    </Section>
  );
}

// --- Connection ----------------------------------------------------------------------------

export function EdgePanel({
  edge,
  nodeLabel,
  onDelete,
  onClose,
}: {
  edge: FlowEdge;
  nodeLabel: (nodeId: string) => string;
  onDelete: () => void;
  onClose: () => void;
}) {
  return (
    <>
      <PanelHeader title="Connection" onClose={onClose} />
      <Section title="Path">
        <p className="text-sm text-fg-2">
          After <strong className="text-fg">{nodeLabel(edge.source)}</strong>, when the result is{" "}
          <Badge tone="accent">{branchLabel(edge.sourceHandle)}</Badge>, the run continues to{" "}
          <strong className="text-fg">{nodeLabel(edge.target)}</strong>.
        </p>
        <p className="text-xs text-fg-3">Drag either end of the line on the canvas to reconnect it.</p>
        <Button variant="danger" size="sm" icon={<TrashIcon className="size-3.5" />} onClick={onDelete}>
          Remove connection
        </Button>
      </Section>
    </>
  );
}

// --- Node --------------------------------------------------------------------------------

/** Focuses the control for an issue's field, trimming the path until something matches. */
function useFocusField(container: React.RefObject<HTMLDivElement | null>, field: string | null, token: number) {
  useEffect(() => {
    if (!field || !container.current) return;
    // Pydantic adds model names (`Rule`, `RuleGroup`) to union paths; they are not part of the form.
    let parts = field.split(".").filter((part) => !/^[A-Z]/.test(part));
    while (parts.length) {
      const target = container.current.querySelector<HTMLElement>(`[data-field="${parts.join(".")}"]`);
      if (target) {
        const control = target.matches("input, select, textarea, button")
          ? target
          : target.querySelector<HTMLElement>("input, select, textarea, button");
        control?.scrollIntoView({ block: "center" });
        control?.focus();
        return;
      }
      parts = parts.slice(0, -1);
    }
  }, [container, field, token]);
}

export function NodePanel({
  node,
  issues,
  variables,
  workflow,
  webhookUrl,
  focus,
  onChange,
  onDelete,
  onClose,
}: {
  node: GraphNode;
  issues: GraphIssue[];
  variables: Variable[];
  workflow: WorkflowDetail;
  webhookUrl: string;
  focus: { field: string | null; token: number };
  onChange: (node: GraphNode) => void;
  onDelete: () => void;
  onClose: () => void;
}) {
  const meta = NODE_META[node.type];
  const Icon = NODE_ICONS[node.type];
  const container = useRef<HTMLDivElement>(null);
  useFocusField(container, focus.field, focus.token);
  const issueFields = issues.map(issueFieldKey);

  return (
    <div ref={container}>
      <PanelHeader
        title={node.label || meta.title}
        subtitle={meta.title}
        icon={
          <span className={classNames("flex size-7 shrink-0 items-center justify-center rounded-md ring-1 ring-inset", meta.iconTone)}>
            <Icon className="size-4" />
          </span>
        }
        onClose={onClose}
      />
      {issues.length > 0 && (
        <div className="border-b border-line px-4 py-3">
          <IssueList issues={issues} />
        </div>
      )}
      <Section title="Step name" description={meta.description}>
        <Input
          aria-label="Step name"
          data-field="label"
          value={node.label ?? ""}
          maxLength={120}
          onChange={(e) => onChange({ ...node, label: e.target.value })}
        />
      </Section>
      {node.type === "trigger" && <TriggerEditor workflow={workflow} webhookUrl={webhookUrl} variables={variables} />}
      {node.type === "condition" && (
        <>
          <Section title="Rules" description="Compare data from the request or earlier steps.">
            <RuleGroupEditor
              group={node.config}
              depth={0}
              path="config"
              variables={variables}
              onChange={(config) => onChange({ ...node, config })}
            />
          </Section>
          <Section title="What happens next">
            <Branches
              items={[
                ["true", "The rules match, so the run takes this path."],
                ["false", "The rules do not match."],
              ]}
            />
          </Section>
        </>
      )}
      {node.type === "webhook" && (
        <WebhookEditor
          key={node.id}
          config={node.config}
          variables={variables}
          advancedHasIssues={issueFields.some((f) => /max_attempts|backoff|timeout/.test(f ?? ""))}
          onChange={(config) => onChange({ ...node, config })}
        />
      )}
      {node.type === "task" && (
        <TaskEditor config={node.config} variables={variables} onChange={(config) => onChange({ ...node, config })} />
      )}
      <p className="px-4 pt-3 text-[11px] text-fg-4">
        Step id <span className="font-mono">{node.id}</span>
        {node.type !== "trigger" && (
          <>
            {" "}
            · other steps read its result as <span className="font-mono">{`{{nodes.${node.id}.output…}}`}</span>
          </>
        )}
      </p>
      {node.type !== "trigger" && (
        <div className="px-4 py-4">
          <Button variant="danger" size="sm" icon={<TrashIcon className="size-3.5" />} onClick={onDelete}>
            Delete step
          </Button>
        </div>
      )}
    </div>
  );
}

// --- Trigger -----------------------------------------------------------------------------

function TriggerEditor({ workflow, webhookUrl, variables }: { workflow: WorkflowDetail; webhookUrl: string; variables: Variable[] }) {
  const fields = variables.filter((v) => v.path.startsWith("trigger.payload."));
  const sample = fields.length
    ? Object.fromEntries(fields.slice(0, 6).map((f) => [f.path.slice("trigger.payload.".length), "…"]))
    : { amount: 250 };
  const curl = [
    `curl -X POST '${webhookUrl || "<start URL>"}' \\`,
    "  -H 'Content-Type: application/json' \\",
    "  -H 'Idempotency-Key: request-001' \\",
    `  -d '${JSON.stringify(sample)}'`,
  ].join("\n");
  return (
    <>
      <TriggerDetails workflow={workflow} webhookUrl={webhookUrl} />
      <Section
        title="Sending data"
        description="Every field of the JSON body is available to later steps as request data."
      >
        <pre className="overflow-x-auto rounded-md border border-line bg-subtle p-2 font-mono text-[11px] leading-relaxed text-fg-2">
          {curl}
        </pre>
        <CopyButton value={curl} label="Copy curl" />
        <p className="text-xs text-fg-3">
          Add <span className="font-mono">?mode=sync</span> to wait for the result. Requests with the same idempotency key
          start only one run.
        </p>
        {fields.length > 0 && (
          <div>
            <p className="mb-1 text-xs font-medium text-fg-2">Request fields this workflow uses</p>
            <div className="flex flex-wrap gap-1">
              {fields.map((f) => (
                <span key={f.path} className="rounded bg-muted px-1.5 py-0.5 font-mono text-[11px] text-fg-2">
                  {f.label}
                </span>
              ))}
            </div>
          </div>
        )}
      </Section>
    </>
  );
}

// --- Condition rules -----------------------------------------------------------------------

function isGroup(item: Rule | RuleGroup): item is RuleGroup {
  return "logic" in item;
}

const asText = (value: unknown) =>
  value === undefined || value === null ? "" : typeof value === "string" ? value : JSON.stringify(value);

const EMPTY_RULE: Rule = { left: "", op: "==", right: "" };

function RuleGroupEditor({
  group,
  depth,
  path,
  variables,
  onChange,
  onRemove,
}: {
  group: RuleGroup;
  depth: number;
  path: string;
  variables: Variable[];
  onChange: (group: RuleGroup) => void;
  onRemove?: () => void;
}) {
  const update = (index: number, item: Rule | RuleGroup) =>
    onChange({ ...group, rules: group.rules.map((r, i) => (i === index ? item : r)) });
  const remove = (index: number) => onChange({ ...group, rules: group.rules.filter((_, i) => i !== index) });

  return (
    <div data-field={path} className={classNames("space-y-2", depth > 0 && "rounded-md border border-line bg-subtle p-2.5")}>
      <div className="flex items-center justify-between gap-2">
        <Tabs
          value={group.logic}
          options={[
            { value: "AND", label: "Match all" },
            { value: "OR", label: "Match any" },
          ]}
          onChange={(logic) => onChange({ ...group, logic })}
        />
        {onRemove && (
          <button type="button" onClick={onRemove} className="text-fg-4 hover:text-red-600" aria-label="Remove group">
            <TrashIcon className="size-4" />
          </button>
        )}
      </div>
      {group.rules.map((item, index) =>
        isGroup(item) ? (
          <RuleGroupEditor
            key={index}
            group={item}
            depth={depth + 1}
            path={`${path}.rules.${index}`}
            variables={variables}
            onChange={(next) => update(index, next)}
            onRemove={() => remove(index)}
          />
        ) : (
          <RuleRow
            key={index}
            rule={item}
            path={`${path}.rules.${index}`}
            variables={variables}
            onChange={(next) => update(index, next)}
            onRemove={() => remove(index)}
          />
        ),
      )}
      <div className="flex gap-1">
        <Button size="sm" variant="ghost" icon={<PlusIcon className="size-3.5" />} onClick={() => onChange({ ...group, rules: [...group.rules, EMPTY_RULE] })}>
          Add rule
        </Button>
        {depth < 2 && (
          <Button
            size="sm"
            variant="ghost"
            icon={<PlusIcon className="size-3.5" />}
            onClick={() => onChange({ ...group, rules: [...group.rules, { logic: "OR", rules: [EMPTY_RULE] }] })}
          >
            Add group
          </Button>
        )}
      </div>
    </div>
  );
}

const templatePath = (value: string) => /^\{\{\s*([\w.]+)\s*\}\}$/.exec(value.trim())?.[1];

function RuleRow({
  rule,
  path,
  variables,
  onChange,
  onRemove,
}: {
  rule: Rule;
  path: string;
  variables: Variable[];
  onChange: (rule: Rule) => void;
  onRemove: () => void;
}) {
  const left = asText(rule.left);
  const known = templatePath(left);
  // Custom mode stays on while typing, even once the text matches a listed variable.
  const [custom, setCustom] = useState(() => left !== "" && !variables.some((v) => v.path === known));

  return (
    <div data-field={path} className="space-y-1.5 rounded-md border border-line bg-surface p-2.5">
      <div className="flex gap-1.5">
        <Select
          aria-label="Field to check"
          data-field={`${path}.left`}
          className="text-xs"
          value={custom ? "__custom" : (known ?? "")}
          onChange={(e) => {
            if (e.target.value === "__custom") {
              setCustom(true);
              onChange({ ...rule, left: left || "{{trigger.payload.}}" });
            } else {
              setCustom(false);
              onChange({ ...rule, left: e.target.value ? `{{${e.target.value}}}` : "" });
            }
          }}
        >
          <option value="">Choose a field…</option>
          {[...new Set(variables.map((v) => v.source))].map((source) => (
            <optgroup key={source} label={source}>
              {variables
                .filter((v) => v.source === source)
                .map((v) => (
                  <option key={v.path} value={v.path}>
                    {v.label}
                  </option>
                ))}
            </optgroup>
          ))}
          <option value="__custom">Another field or value…</option>
        </Select>
        <button type="button" onClick={onRemove} className="px-1 text-fg-4 hover:text-red-600" aria-label="Remove rule">
          <TrashIcon className="size-4" />
        </button>
      </div>
      {custom && (
        <Input
          aria-label="Custom field"
          placeholder="{{trigger.payload.category}}"
          className="font-mono text-xs"
          value={left}
          onChange={(e) => onChange({ ...rule, left: e.target.value })}
        />
      )}
      <div className="flex gap-1.5">
        <div className="w-36 shrink-0">
        <Select
          aria-label="Comparison"
          data-field={`${path}.op`}
          className="text-xs"
          value={rule.op}
          onChange={(e) => onChange({ ...rule, op: e.target.value as Rule["op"] })}
        >
          {OPERATORS.map((op) => (
            <option key={op.value} value={op.value}>
              {op.label}
            </option>
          ))}
        </Select>
        </div>
        {rule.op !== "is_empty" && (
          <Input
            aria-label="Value to compare with"
            data-field={`${path}.right`}
            placeholder="Value"
            className="text-xs"
            value={asText(rule.right)}
            onChange={(e) => onChange({ ...rule, right: e.target.value })}
          />
        )}
      </div>
    </div>
  );
}

// --- Webhook -----------------------------------------------------------------------------

function WebhookEditor({
  config,
  variables,
  advancedHasIssues,
  onChange,
}: {
  config: WebhookConfig;
  variables: Variable[];
  advancedHasIssues: boolean;
  onChange: (config: WebhookConfig) => void;
}) {
  // Local text state: headers may be mid-edit (empty or duplicate keys) and the body mid-typing.
  const [headers, setHeaders] = useState(() => Object.entries(config.headers ?? {}));
  const [bodyText, setBodyText] = useState(() =>
    config.body === undefined || config.body === null ? "" : JSON.stringify(config.body, null, 2),
  );
  const [bodyError, setBodyError] = useState<string | null>(null);
  const body = useRef<HTMLTextAreaElement>(null);

  const updateHeaders = (rows: [string, string][]) => {
    setHeaders(rows);
    onChange({ ...config, headers: Object.fromEntries(rows.filter(([key]) => key.trim())) });
  };

  const updateBody = (text: string) => {
    setBodyText(text);
    if (!text.trim()) {
      setBodyError(null);
      onChange({ ...config, body: null });
      return;
    }
    try {
      onChange({ ...config, body: JSON.parse(text) as unknown });
      setBodyError(null);
    } catch {
      setBodyError("Not valid JSON yet; the last valid body is kept.");
    }
  };

  const insertIntoBody = (template: string) => {
    const el = body.current;
    const at = el?.selectionStart ?? bodyText.length;
    const end = el?.selectionEnd ?? bodyText.length;
    updateBody(bodyText.slice(0, at) + template + bodyText.slice(end));
  };

  // A cleared input falls back to the engine default rather than sending an empty value.
  const number = (value: string, fallback: number) => (value === "" ? fallback : Number(value));
  const attempts = config.max_attempts ?? 3;

  return (
    <>
      <Section title="Request" description="Where to send the data.">
        <Field label="Method and URL">
          {(id) => (
            <div className="flex gap-1.5">
              <div className="w-24 shrink-0">
              <Select
                aria-label="Method"
                data-field="config.method"
                className="text-xs"
                value={config.method ?? "POST"}
                onChange={(e) => onChange({ ...config, method: e.target.value })}
              >
                {HTTP_METHODS.map((method) => (
                  <option key={method}>{method}</option>
                ))}
              </Select>
              </div>
              <div className="min-w-0 flex-1">
                <TemplateInput
                  id={id}
                  label="URL"
                  field="config.url"
                  placeholder="https://api.example.com/refunds"
                  value={config.url}
                  variables={variables}
                  onChange={(url) => onChange({ ...config, url })}
                />
              </div>
            </div>
          )}
        </Field>
      </Section>
      <Section title="Request data" description="Use the variable button to include request data or earlier results.">
        <div className="space-y-1.5" data-field="config.headers">
          <p className="text-xs font-medium text-fg-2">Headers</p>
          {headers.map(([key, value], index) => (
            <div key={index} className="flex gap-1.5">
              <Input
                aria-label="Header name"
                placeholder="Name"
                className="text-xs"
                value={key}
                onChange={(e) => updateHeaders(headers.map((row, i) => (i === index ? [e.target.value, row[1]] : row)))}
              />
              <Input
                aria-label="Header value"
                placeholder="Value"
                className="font-mono text-xs"
                value={value}
                onChange={(e) => updateHeaders(headers.map((row, i) => (i === index ? [row[0], e.target.value] : row)))}
              />
              <button
                type="button"
                className="px-1 text-fg-4 hover:text-red-600"
                aria-label="Remove header"
                onClick={() => updateHeaders(headers.filter((_, i) => i !== index))}
              >
                <TrashIcon className="size-4" />
              </button>
            </div>
          ))}
          <Button size="sm" variant="ghost" icon={<PlusIcon className="size-3.5" />} onClick={() => setHeaders([...headers, ["", ""]])}>
            Add header
          </Button>
        </div>
        {config.method !== "GET" && (
          <Field label="JSON body" error={bodyError ?? undefined} hint={
            <>
              Variables work inside strings, e.g. <code className="font-mono">"{"{{trigger.payload.id}}"}"</code>
            </>
          }>
            {(id) => (
              <div className="space-y-1.5">
                <Textarea
                  ref={body}
                  id={id}
                  data-field="config.body"
                  rows={6}
                  className="font-mono text-xs"
                  value={bodyText}
                  onChange={(e) => updateBody(e.target.value)}
                  invalid={bodyError !== null}
                />
                <div className="flex justify-end">
                  <VariablePicker variables={variables} onPick={insertIntoBody} />
                </div>
              </div>
            )}
          </Field>
        )}
      </Section>
      <Section title="What happens next">
        <Branches
          items={[
            ["success", "The service answered with a 2xx status."],
            ["failure", `Every attempt failed. Without this path the run stops as failed.`],
          ]}
        />
        <Disclosure
          title="Retries and timeout"
          summary={`${attempts} attempt${attempts === 1 ? "" : "s"}, ${config.timeout_seconds ?? 10}s timeout`}
          defaultOpen={advancedHasIssues}
        >
          <div className="grid grid-cols-3 gap-2">
            <Field label="Attempts" hint="1–5">
              {(id) => (
                <Input id={id} data-field="config.max_attempts" type="number" min={1} max={5} value={attempts}
                  onChange={(e) => onChange({ ...config, max_attempts: number(e.target.value, 3) })} />
              )}
            </Field>
            <Field label="Delay (s)" hint="Between tries">
              {(id) => (
                <Input id={id} data-field="config.backoff_seconds" type="number" min={0} max={3600} value={config.backoff_seconds ?? 2}
                  onChange={(e) => onChange({ ...config, backoff_seconds: number(e.target.value, 2) })} />
              )}
            </Field>
            <Field label="Timeout (s)" hint="1–30">
              {(id) => (
                <Input id={id} data-field="config.timeout_seconds" type="number" min={1} max={30} value={config.timeout_seconds ?? 10}
                  onChange={(e) => onChange({ ...config, timeout_seconds: number(e.target.value, 10) })} />
              )}
            </Field>
          </div>
          <p className="text-xs text-fg-3">
            Network errors and non-2xx responses are retried. Each request is signed with{" "}
            <span className="font-mono">X-Webhook-Signature</span> and carries an{" "}
            <span className="font-mono">X-Idempotency-Key</span>.
          </p>
        </Disclosure>
      </Section>
    </>
  );
}

// --- Human task --------------------------------------------------------------------------

const MAX_CONTEXT_FIELDS = 20;

/**
 * What the reviewer sees besides the form. Both are templates resolved once, when the task opens,
 * and stored with it: the reviewer sees only these values, never the whole request.
 */
function ReviewerBrief({
  config,
  variables,
  onChange,
}: {
  config: TaskConfig;
  variables: Variable[];
  onChange: (config: TaskConfig) => void;
}) {
  const context = config.context ?? [];
  const setRow = (index: number, row: { label: string; value: string }) =>
    onChange({ ...config, context: context.map((item, i) => (i === index ? row : item)) });
  return (
    <Section
      title="For the reviewer"
      description="Optional. Values are filled in when the task opens; the reviewer sees only what you list here."
    >
      <Field label="Instructions" hint="What to check before deciding. Plain text with optional variables.">
        {(id) => (
          <TemplateInput
            id={id}
            field="config.instructions"
            mono={false}
            multiline
            placeholder="Check the fee amount against the student's account before approving."
            value={config.instructions ?? ""}
            variables={variables}
            onChange={(instructions) => onChange({ ...config, instructions })}
          />
        )}
      </Field>
      <div className="space-y-2">
        <p className="text-xs font-medium text-fg-2">Request details</p>
        {context.length === 0 && (
          <p className="text-xs text-fg-3">Add labelled values from the request, such as an amount or a customer name.</p>
        )}
        {context.map((row, index) => (
          <div key={index} className="space-y-1.5 rounded-md border border-line bg-subtle/60 p-2.5" data-field={`config.context.${index}`}>
            <div className="flex items-center gap-2">
              <Input
                aria-label={`Label of detail ${index + 1}`}
                data-field={`config.context.${index}.label`}
                placeholder="Label, e.g. Amount"
                maxLength={80}
                value={row.label}
                onChange={(e) => setRow(index, { ...row, label: e.target.value })}
              />
              <button
                type="button"
                aria-label={`Remove detail ${index + 1}`}
                className="rounded-md p-1.5 text-fg-4 hover:bg-muted hover:text-red-600"
                onClick={() => onChange({ ...config, context: context.filter((_, i) => i !== index) })}
              >
                <TrashIcon className="size-4" />
              </button>
            </div>
            <TemplateInput
              label={`Value of detail ${index + 1}`}
              field={`config.context.${index}.value`}
              placeholder="{{trigger.payload.amount}}"
              value={row.value}
              variables={variables}
              onChange={(value) => setRow(index, { ...row, value })}
            />
          </div>
        ))}
        <Button
          size="sm"
          icon={<PlusIcon className="size-3.5" />}
          disabled={context.length >= MAX_CONTEXT_FIELDS}
          onClick={() => onChange({ ...config, context: [...context, { label: "", value: "" }] })}
        >
          Add detail
        </Button>
      </div>
    </Section>
  );
}

function TaskEditor({
  config,
  variables,
  onChange,
}: {
  config: TaskConfig;
  variables: Variable[];
  onChange: (config: TaskConfig) => void;
}) {
  const taskTypes = useTaskTypes();
  const users = useUsers();
  const assignee = config.assignee;
  const taskType = taskTypes.data?.find((t) => t.id === config.task_type_id);
  const activeUsers = users.data?.filter((u) => u.is_active) ?? [];
  const sharedNames = new Set(activeUsers.map((u) => u.name).filter((name, i, all) => all.indexOf(name) !== i));
  const chosen = assignee.mode === "static" ? users.data?.find((u) => u.id === assignee.user_id) : undefined;

  return (
    <>
      <Section title="Task" description="The run pauses here until the assignee decides.">
        <Field
          label="Form to fill in"
          hint={
            <>
              Forms are managed under <Link className="text-accent hover:underline" to="/admin/task-types">Task forms</Link>.
            </>
          }
        >
          {(id) => (
            <Select
              id={id}
              data-field="config.task_type_id"
              value={config.task_type_id}
              onChange={(e) => onChange({ ...config, task_type_id: e.target.value })}
            >
              <option value="">Choose a form…</option>
              {taskTypes.data?.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Task title" hint="Shown in the assignee's task list.">
          {(id) => (
            <TemplateInput
              id={id}
              field="config.title"
              mono={false}
              multiline
              placeholder="Review ticket {{trigger.payload.ticket_id}}"
              value={config.title}
              variables={variables}
              onChange={(title) => onChange({ ...config, title })}
            />
          )}
        </Field>
        <div className="space-y-1.5" data-field="config.assignee">
          <p className="text-xs font-medium text-fg-2">Assign to</p>
          <Tabs
            value={assignee.mode}
            options={[
              { value: "static", label: "A specific person" },
              { value: "dynamic", label: "Person named in the data" },
            ]}
            onChange={(mode) =>
              onChange({
                ...config,
                assignee: mode === "static" ? { mode, user_id: "" } : { mode, template: "" },
              })
            }
          />
          {assignee.mode === "static" ? (
            <>
              <Select
                aria-label="Assignee"
                data-field="config.assignee.user_id"
                value={assignee.user_id}
                onChange={(e) => onChange({ ...config, assignee: { mode: "static", user_id: e.target.value } })}
              >
                <option value="">Choose a person…</option>
                {activeUsers.map((u) => (
                  <option key={u.id} value={u.id} title={u.email}>
                    {sharedNames.has(u.name) ? `${u.name} · ${u.email}` : u.name}
                  </option>
                ))}
              </Select>
              {chosen && (
                <div className="rounded-md border border-line bg-subtle px-3 py-2 text-xs">
                  <p className="break-words font-medium text-fg">{chosen.name}</p>
                  <p className="break-all text-fg-3">{chosen.email}</p>
                </div>
              )}
            </>
          ) : (
            <>
              <TemplateInput
                label="Assignee from data"
                field="config.assignee.template"
                placeholder="{{trigger.payload.manager_email}}"
                value={assignee.template}
                variables={variables}
                onChange={(template) => onChange({ ...config, assignee: { mode: "dynamic", template } })}
              />
              <p className="text-xs text-fg-3">Must be the email or id of an active user when the task opens.</p>
            </>
          )}
        </div>
      </Section>
      <ReviewerBrief config={config} variables={variables} onChange={onChange} />
      <Section title="What happens next">
        <Branches
          items={[
            ["complete", "The assignee submits the form with Complete."],
            ["reject", "The assignee rejects the task."],
          ]}
        />
        <p className="text-xs text-fg-3">The submitted values are available to later steps.</p>
      </Section>
      {taskType && (
        <Section title="Form preview" description={`What ${taskType.name} looks like to the assignee.`}>
          <div className="rounded-md border border-line bg-surface p-3 shadow-xs">
            <TaskFormPreview fields={taskType.fields} />
          </div>
        </Section>
      )}
    </>
  );
}
