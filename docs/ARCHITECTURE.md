# Nodify — Architecture & Build Spec

> Source of truth for the build. Section numbers like §1.3 refer to the original requirements brief, which is kept outside the repo.
> Timeline: code complete by **Sunday 20 Dec 2026, night (IST)**.
> Guiding rule: *a partial but correct system beats a complete one that breaks.* Build only what is listed here, and make each part work end to end before starting the next.

---

## 1. Problem and users

Organisations want routine processes (support tickets, onboarding, approvals) to move from step to step without writing integration code each time, with automated actions and human decisions coordinated in one place. **Nodify** (*Design workflows. Orchestrate operations.*) is a **multi-tenant workflow orchestration platform** built on a workflow engine:

- each organisation (tenant) builds its own workflows, either by hand on a canvas or with an AI assistant
- an external system starts a workflow with an HTTP call
- the workflow branches on data, calls external APIs and pauses for a person to act
- each tenant's data is isolated **at the database layer**

| Role | Can do |
|---|---|
| Platform super admin | Create, suspend and delete tenants; create each tenant's first admin. There is no self sign-up. |
| Tenant admin | Manage users, task types and settings; build, publish and roll back workflows; use the AI assistant; view run history and the audit log; reassign tasks |
| Tenant member | Log in, see assigned tasks and notifications, fill in the task form, complete or reject |
| External system | `POST` a JSON payload to a workflow's URL (sync or async), then poll the run status |

### In scope
Everything in §1.1–§1.5, plus the seed script, tests, README and architecture PDF.

### Out of scope for v1
- Parallel branches, joins and loops (v1 runs one active path)
- Message brokers (Redis, RabbitMQ, Celery)
- Email or SMS notifications (in-app only)
- MCP, RAG and autonomous runtime agents (the AI only helps *author* workflows)
- SSRF host allowlists and hosting

---

## 2. System context

```mermaid
flowchart LR
    subgraph FE["workflow-engine-frontend, separate project"]
        UI["React SPA<br/>builder, tasks, runs, admin"]
    end

    EXT["External system<br/>CRM or ticketing tool"]

    subgraph BE["workflow-engine-backend, separate project"]
        API["FastAPI REST API"]
        AIM["AI authoring module"]
        WK["Worker process(es)"]
    end

    DB[("PostgreSQL 16<br/>RLS forced on every tenant table")]
    LLM["LLM API"]
    TGT["External APIs<br/>or local mock receiver"]

    UI -- "[1] JWT with user_id + tenant_id" --> API
    EXT -- "[2] POST /hooks/tenant_id/hook_token" --> API
    API --> AIM
    AIM -- "[3] tenant-scoped catalogue only" --> LLM
    API -- "[4] set app.tenant_id per transaction" --> DB
    WK -- "[5] claim_next_run then scope every transaction" --> DB
    WK -- "outbound webhook node" --> TGT
```

**Where tenant isolation happens**

| # | Boundary | Control |
|---|---|---|
| 1 | Browser → API | Verify the JWT signature, begin the transaction, set scope from the **verified** `tenant_id` claim, then reload the user and tenant under RLS and check both are active. A `tenant_id` in a request body is never trusted. |
| 2 | External trigger | Scope is set from the tenant in the URL path, then `hook_token` is looked up inside that scope. The unguessable token authenticates the caller. A token from another tenant finds nothing (404). |
| 3 | AI | The context builder runs inside the tenant's DB scope, so it can only read that tenant's users and task types. |
| 4 | API → DB | An `after_begin` session event runs `set_config('app.tenant_id', tid, true)` at the start of **every** transaction, including those after a commit. RLS filters every read and checks every write. |
| 5 | Worker → DB | Connected as `wf_worker`, the only role allowed to execute the `SECURITY DEFINER` claim function. It returns `run_id`, `tenant_id` and a `lease_token`. The worker puts `tenant_id` in `session.info`, so every later transaction is re-scoped automatically and runs under RLS. |

### Two independent projects

| Project | Contains | Runs as |
|---|---|---|
| `workflow-engine-backend/` (Python) | REST API, worker, engine, AI module, migrations, seed, tests | `api` (uvicorn :8000), `worker` (`python -m app.worker`, one or more), Postgres on Neon |
| `workflow-engine-frontend/` (TypeScript) | React SPA only | `web` (Vite :5173) |

- Each project has its own dependencies, `.env.example`, README and tests. **Neither imports code from the other.**
- The only link between them is the HTTP API, described by the backend's OpenAPI spec (§9.1).
- The worker stays in the backend project: it shares the models and engine with the API, and runs as a separate process. Splitting it into its own service is out of scope.
- Hosted demo only: on a single free web service with no worker service (Render Free), `RUN_WORKER_IN_API=true` runs the same `run_worker()` loop on a thread inside the API (`EmbeddedWorker`, one per process, own `wf_worker` pool, started and stopped by the lifespan). Claims, leases and recovery are unchanged. Locally the worker stays a separate process.
- The frontend is a pure client. All validation, permissions and tenant checks happen in the backend; the frontend only shows the errors it gets back.

---

## 3. Tech stack

| Layer | Choice |
|---|---|
| Frontend | React + TypeScript + Vite, `@xyflow/react` (React Flow), TanStack Query, Tailwind, React Router |
| API types | `openapi-typescript` generates TS types from the backend's `/openapi.json` (`npm run gen:api`) |
| Backend | Python 3.12 managed by `uv` (`uv.lock` committed), FastAPI (sync endpoints), Pydantic v2, pydantic-settings |
| DB access | SQLAlchemy `>=2.0,<2.1` (sync, psycopg 3), Alembic migrations |
| Database | PostgreSQL 16 with row-level security, hosted on **Neon** (direct host, `sslmode=require`). |
| Auth | JWT (PyJWT), bcrypt password hashes |
| HTTP client | httpx (outbound webhook node) |
| Uploads | python-multipart (FastAPI `UploadFile` for `POST /api/files`) |
| AI (M8, approved change) | **LangGraph** orchestrates the AI Architect conversation (one stateful agent, §10). LLM provider chosen by `AI_PROVIDER` with failover in `AI_PROVIDER_ORDER`: **Groq** (default, `GROQ_MODEL=openai/gpt-oss-120b`), **Gemini** (`GEMINI_MODEL=gemini-3.8-flash`) or **NVIDIA** (approved Dec 2026; `NVIDIA_MODEL=nvidia/nemotron-3.5-super-vl-120b-a12b` on NVIDIA's OpenAI-compatible hosted API). All are called over REST with httpx using provider-native JSON-Schema output; no provider SDK. Fallback models (`*_FALLBACK_MODEL`, then the other providers in `AI_PROVIDER_ORDER` that have a key) take over on rate limits, timeouts and outages. |
| Tests | pytest. Unit tests are pure Python; integration tests run against the `workflow_engine_test` database on Neon. |
| Local infra | Backend: Postgres on Neon; api and worker run locally. Frontend: `npm run dev`. No app Dockerfiles: the brief asks for a local setup from the README. |
| Lint | Backend: Ruff (dev dependency only). Frontend: ESLint with typescript-eslint. |

No Redis, Celery, LangChain chains, RAG, vector stores, MCP, LangSmith or extra frameworks. LangGraph (which brings `langchain-core` transitively) is used only for AI Architect conversations; the execution engine does not use it.

**Version pins**: TypeScript is pinned to `5.9.3` because typescript-eslint and openapi-typescript don't support TypeScript 7. Other dependencies use compatible ranges, and both projects commit their lockfiles (`uv.lock`, `package-lock.json`). Frontend tests: none in M0 (lint, build and manual checks); reconsider in M7.

---

## 4. Multi-tenancy

### Strategy: shared schema + forced RLS
- Every tenant table has `tenant_id uuid NOT NULL`. RLS is **enabled and forced**.
- The app connects as `wf_app`, which does not own the tables. **No role has `BYPASSRLS`**: the few legitimate cross-tenant paths (platform administration, the worker claim) go through **role-targeted RLS policies** that grant exactly the commands they need (decided in M1).
- With no tenant set, the policy compares against `NULL`, so reads return **0 rows** and writes **fail**. This is the "fails safe" requirement.

### DB roles
| Role | Used by | Privileges |
|---|---|---|
| `wf_owner` | Alembic migrations; owns every table and `claim_next_run()` | Creates the schema objects. Tables have RLS **forced**, so as a table owner it is still filtered: its only cross-tenant access is the role-targeted policies below, which back `claim_next_run()`. Its URL is used by migrations only, never by the API or worker. |
| `wf_app` | API tenant routes, including the tenant-deletion step | DML on tenant tables, subject to RLS. On `tenants`: `SELECT`, `UPDATE`, `DELETE` (no `INSERT`). |
| `wf_worker` | Worker process | Same DML grants as `wf_app` (subject to RLS), plus `EXECUTE` on `claim_next_run()` |
| `wf_platform` | `/platform` routes (list, create, suspend tenants; create first admin) and login lookup by email | Cross-tenant access only through its role-targeted policies (below). **No `DELETE` anywhere.** Every statement names its target, e.g. `WHERE id = :tenant_id`. |

**Setup on Neon** (direct host, not `-pooler`, with `sslmode=require`):
- All four roles are created with plain SQL as the Neon project owner role (`neondb_owner`), by `scripts/db_bootstrap.py`. No roles are created in the Neon console, and **no ownership is transferred**: databases stay owned by `neondb_owner`, which grants `wf_owner` `USAGE, CREATE` on schema `public` and the other roles `USAGE`. Everything `wf_owner` then creates in migrations is owned by `wf_owner`.
- Databases: `workflow_engine` (development) and `workflow_engine_test` (integration tests only, never real data).
- **One configured URL**: `DATABASE_URL` is the `neondb_owner` URI exactly as copied from the Neon dashboard (backend `.env`, never committed). `postgresql://` and `postgresql+psycopg://` are accepted and normalised to `postgresql+psycopg://`. A `-pooler` host is replaced by the direct host (remove `-pooler` from the hostname), and the API logs that once at startup without the URL.
- **Derived role URLs** (pure functions in `app/core/config.py`): each role connects with the same host and query parameters, as itself, to `workflow_engine`, or to `workflow_engine_test` for tests. Its password is `hex(HMAC-SHA256(key = owner password, msg = role name))`. `scripts/db_bootstrap.py apply` uses the same derivation to create or re-password the roles, so after rotating the owner password, re-running `apply` (and restarting the processes) keeps everything working.
- **Optional overrides**: `DATABASE_URL_OWNER`, `_APP`, `_WORKER`, `_PLATFORM` and the matching `TEST_DATABASE_URL_*` replace a derived URL when set. Roles are shared by both databases, so a role's test URL must keep its dev password.
- Derived URLs and passwords are held as `SecretStr` and never logged, printed or included in error messages; settings validation errors omit input values.
- Migrations grant table privileges to each role explicitly. Only the platform delete service runs `DELETE` on `tenants`, as `wf_app`.

### Policy (applied to every tenant table in a migration)
```sql
ALTER TABLE workflows ENABLE ROW LEVEL SECURITY;
ALTER TABLE workflows FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON workflows
  USING      (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
  WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid);
-- tenants table: same policy, but on id instead of tenant_id
```

**Role-targeted policies** (permissive, so they are OR-ed with `tenant_isolation`; each also needs the matching table grant):

| Table | `TO wf_platform` | `TO wf_owner` |
|---|---|---|
| `tenants` | `SELECT`, `INSERT`, `UPDATE` | `SELECT` |
| `users` | `SELECT`, `INSERT` | none |
| `audit_logs` | `INSERT` only | none |
| `workflow_runs` | none | `SELECT`, `UPDATE` |

```sql
CREATE POLICY platform_select ON tenants FOR SELECT TO wf_platform USING (true);
CREATE POLICY owner_claim_select ON workflow_runs FOR SELECT TO wf_owner USING (true);
-- ... one policy per (table, command, role) in the table above
```

- No `DELETE` policy exists for `wf_platform` or `wf_owner`, so neither can delete tenant rows even by mistake.
- `audit_logs` has no `SELECT` policy for `wf_platform`, so its inserts must not use `RETURNING` (Postgres checks `RETURNING` rows against `SELECT` policies). Ids and timestamps are supplied by the insert itself.
- `claim_next_run()` is `SECURITY DEFINER` and owned by `wf_owner`, so it runs under the `wf_owner` policies: it can see and update any tenant's runs and read `tenants.status`, and nothing else. `EXECUTE` is revoked from `PUBLIC` and granted only to `wf_worker`.

### Tenant context propagation

```mermaid
sequenceDiagram
    participant B as Browser
    participant D as get_tenant_session dependency
    participant S as Service layer
    participant DB as PostgreSQL

    B->>D: request + Bearer JWT
    D->>D: verify JWT signature and expiry, read tenant_id claim
    D->>DB: BEGIN, after_begin hook runs set_config('app.tenant_id', tid, true)
    D->>DB: load user + tenant (RLS scoped)
    alt user inactive or tenant suspended
        D-->>B: 401 / 403
    end
    D->>S: scoped Session
    S->>DB: queries (RLS scopes them even without a WHERE tenant_id)
    S->>DB: write + audit_logs row, same transaction
    D->>DB: COMMIT (transaction-local setting cleared, safe for pooling)
```

- `SET LOCAL` doesn't accept bind parameters, so use `SELECT set_config('app.tenant_id', :tid, true)`.
- The setting is transaction-local and disappears on commit. So scoping lives in a SQLAlchemy `after_begin` event that reads `session.info["tenant_id"]` and re-applies it to every new transaction. This covers the API, worker steps and sync polling. A session without `tenant_id` gets no scope, and therefore sees nothing.
- Platform routes get a separate `platform_session()` on the `wf_platform` engine. Tenant code never imports it.
- **Composite foreign keys**: each parent has `UNIQUE (tenant_id, id)`, and children reference `(tenant_id, parent_id)`. A task therefore cannot point at another tenant's user or run. This matters because foreign-key checks bypass RLS.
- **Version consistency**: `workflow_versions` has `UNIQUE (tenant_id, workflow_id, id)`. Both `workflows (tenant_id, id, live_version_id)` and `workflow_runs (tenant_id, workflow_id, version_id)` reference it. The live pointer and each run's version must therefore belong to the same workflow. Rollback to another workflow's version fails at the DB.
- **Deleting a tenant**: the platform route (authorised as a platform admin) opens a `wf_app` session scoped to the target, then runs `DELETE FROM tenants WHERE id = :target_id`. It asserts exactly 1 row was affected (otherwise rollback), commits, then removes only `uploads/{target_id}/`. `ON DELETE CASCADE` removes the rest. Because this runs under RLS, a missing `WHERE` still can't touch other tenants. **Test:** create two tenants with files, delete A, and check B is intact.
- **Suspending a tenant**: sets `tenants.status = 'suspended'`. Logins get 403, triggers get 423, and `claim_next_run()` skips the tenant's runs, which resume after reactivation.

### Audit log
Every **business write** (a change to a tenant's users, settings, task types, workflows, versions, runs, tasks or files) adds an `audit_logs` row in the same transaction: tenant, actor, action, entity, id, changed fields and timestamp. Admins can filter by entity, actor and date range.

- ORM writes are captured by a SQLAlchemy `after_flush` hook in `app/core/audit.py` (M3). `after_flush` rather than `before_flush`, so a new tenant's row is inserted before its first audit row; `commit()` flushes again until the session is clean, so the audit rows commit in the same transaction.
- Direct SQL that creates or changes a business entity calls `audit(session, ...)` explicitly. The main ones are the trigger's `INSERT ... ON CONFLICT` for runs and the worker's fenced run updates.
- Each session names its actor with `set_actor(session, Actor(...))`. An audited write in a session with no actor raises instead of leaving an unattributed change.
- Large run data (`context`, `input_payload`, node `input`/`output`, `form_schema`) is recorded as `"<updated>"`: it is already kept on the row itself.
- **Not audited** (bookkeeping, not write actions): `rate_counters` increments, claim/lease columns, and `audit_logs` itself. Auditing these would write one log row per trigger call and bury the real history.
- **Redacted** from `changes`: `password_hash`, `signing_secret`, and sensitive webhook header values.

| Write comes from | `actor_type` | `actor_id` |
|---|---|---|
| Tenant user (UI/API) | `user` | `users.id` |
| Platform super admin (create tenant, first admin, suspend) | `platform_admin` | `platform_admins.id`, written into that tenant's log |
| External trigger (new run) | `trigger` | `workflows.id` the hook belongs to |
| Worker (node results, task creation) | `worker` | null |
| Task decision | `user` | the assignee |

Deleting a tenant removes its audit log along with its other data, as the brief requires. The deletion itself is recorded only in the runtime log (`tenant.deleted tenant_id=… platform_admin_id=…`); see §15.

### Tenant settings
| Setting | Used for |
|---|---|
| `timezone` | Stored in UTC. The UI shows every timestamp (runs, tasks, audit) in the tenant's timezone. |
| `signing_secret` | Signs **outbound** webhook requests: `X-Webhook-Signature: sha256=<HMAC of body>`, so receivers can verify the call came from this tenant (§7). |
| `rate_limit_per_min` | Trigger rate ceiling; returns 429 above it (§8) |

---

## 5. Data model

```mermaid
erDiagram
    TENANTS ||--o{ USERS : has
    TENANTS ||--o{ TASK_TYPES : defines
    TENANTS ||--o{ WORKFLOWS : owns
    WORKFLOWS ||--o{ WORKFLOW_VERSIONS : publishes
    WORKFLOWS ||--o{ WORKFLOW_RUNS : starts
    WORKFLOW_VERSIONS ||--o{ WORKFLOW_RUNS : "runs on"
    WORKFLOW_RUNS ||--o{ NODE_RUNS : records
    WORKFLOW_RUNS ||--o{ TASKS : creates
    TASK_TYPES ||--o{ TASKS : "form schema"
    USERS ||--o{ TASKS : "assigned to"
    USERS ||--o{ NOTIFICATIONS : receives
    TENANTS ||--o{ AUDIT_LOGS : logs
    TENANTS ||--o{ FILES : stores
    TENANTS ||--o{ AI_SESSIONS : has
    TENANTS ||--o{ RATE_COUNTERS : limits

    TENANTS {
        uuid id PK
        text name
        text status "active or suspended"
        text timezone
        text signing_secret
        int rate_limit_per_min
        timestamptz created_at
    }
    USERS {
        uuid id PK
        uuid tenant_id FK "TENANT"
        text email UK "unique across all tenants"
        text name
        text password_hash
        text role "admin or member"
        bool is_active
        timestamptz created_at
    }
    TASK_TYPES {
        uuid id PK
        uuid tenant_id FK "TENANT"
        text name
        jsonb fields "name, type, required, default, options"
    }
    WORKFLOWS {
        uuid id PK
        uuid tenant_id FK "TENANT"
        text name
        text status "active or archived"
        text hook_token UK
        jsonb draft_graph
        uuid live_version_id FK "nullable"
        uuid created_by FK
        timestamptz updated_at
    }
    WORKFLOW_VERSIONS {
        uuid id PK
        uuid tenant_id FK "TENANT"
        uuid workflow_id FK
        int version_no
        jsonb graph "immutable snapshot"
        uuid published_by FK
        timestamptz published_at
    }
    WORKFLOW_RUNS {
        uuid id PK
        uuid tenant_id FK "TENANT"
        uuid workflow_id FK
        uuid version_id FK
        text status "queued running paused success failed"
        text mode "sync or async"
        text idempotency_key "nullable"
        text payload_hash
        jsonb input_payload
        jsonb context "trigger + node outputs"
        text current_node_id
        jsonb output "last executed node output"
        jsonb error
        timestamptz next_attempt_at
        timestamptz locked_until
        uuid lease_token "current claim"
        timestamptz created_at
        timestamptz finished_at
    }
    NODE_RUNS {
        uuid id PK
        uuid tenant_id FK "TENANT"
        uuid run_id FK
        int seq
        text node_id
        text node_type
        text status "running success failed waiting"
        jsonb input "rendered config"
        jsonb output
        int attempts
        jsonb error
        timestamptz started_at
        timestamptz finished_at
    }
    TASKS {
        uuid id PK
        uuid tenant_id FK "TENANT"
        uuid run_id FK
        text node_id
        uuid task_type_id FK
        uuid assignee_id FK
        text title "rendered from the node's title template at creation"
        text status "open completed rejected"
        jsonb form_schema "snapshot of task type fields"
        text instructions "rendered reviewer instructions (M7, migration 0004)"
        jsonb context "rendered labelled values [{label, value}] (M7, migration 0004)"
        jsonb form_data
        uuid decided_by FK
        timestamptz created_at
        timestamptz decided_at
    }
    NOTIFICATIONS {
        uuid id PK
        uuid tenant_id FK "TENANT"
        uuid user_id FK
        text message
        text link "/tasks/id"
        timestamptz read_at
        timestamptz created_at
    }
    AUDIT_LOGS {
        uuid id PK
        uuid tenant_id FK "TENANT"
        text actor_type "user platform_admin trigger worker"
        uuid actor_id "nullable"
        text action "create update delete"
        text entity
        uuid entity_id
        jsonb changes
        timestamptz created_at
    }
    FILES {
        uuid id PK
        uuid tenant_id FK "TENANT"
        uuid uploaded_by FK
        text filename
        text path
        int size_bytes
        timestamptz created_at
    }
    AI_SESSIONS {
        uuid id PK
        uuid tenant_id FK "TENANT"
        uuid workflow_id FK
        uuid created_by FK
        jsonb messages
        jsonb last_proposal
        int revision
        timestamptz created_at
        timestamptz updated_at
    }
    RATE_COUNTERS {
        uuid tenant_id PK "TENANT"
        timestamptz window_start PK
        int count
    }
```

**Nullable columns**: every column is `NOT NULL` except:
- `workflows.live_version_id`
- `workflow_runs.idempotency_key`, `.output`, `.error`, `.locked_until`, `.lease_token`, `.finished_at`
- `node_runs.output`, `.error`, `.finished_at`
- `tasks.form_data`, `.decided_by`, `.decided_at`
- `notifications.read_at`
- `audit_logs.actor_id`, `.entity_id`, `.changes`
- `ai_sessions.workflow_id`, `.last_proposal`

`jsonb` columns default to `'{}'` where they are NOT NULL.

`PLATFORM_ADMINS (id, email, password_hash)` sits outside tenancy and has no RLS; only `wf_platform` is granted access to it.

### Indexes
| Table | Index | Why |
|---|---|---|
| workflow_runs | `(tenant_id, workflow_id, created_at DESC)` | Run history list, newest first |
| workflow_runs | `UNIQUE (tenant_id, workflow_id, idempotency_key) WHERE idempotency_key IS NOT NULL` | Duplicate triggers resolved by the DB |
| workflow_runs | partial `(next_attempt_at) WHERE status = 'queued'` | Fast worker claim. Index size tracks pending work only. |
| workflow_runs | partial `(locked_until) WHERE status = 'running'` | Reclaim runs whose lease expired |
| node_runs | `(tenant_id, run_id, seq)` | Run detail, step by step |
| tasks | `(tenant_id, assignee_id, status)` | "My open tasks" inbox |
| audit_logs | `(tenant_id, created_at DESC)`, `(tenant_id, entity, entity_id)` | Audit queries |
| workflow_versions | `UNIQUE (workflow_id, version_no)` | Ordered versions |

At larger scale, partition `workflow_runs` and `node_runs` by month on `created_at`. Future work; don't build it.

---

## 6. Workflow graph format

The canvas and the AI produce the same JSON. It is stored in `workflows.draft_graph` and frozen in `workflow_versions.graph`.

```json
{
  "nodes": [
    { "id": "trigger", "type": "trigger", "label": "Ticket raised", "position": {"x": 0, "y": 0}, "config": {} },
    { "id": "is_fee", "type": "condition", "label": "Fee ticket?", "position": {"x": 250, "y": 0},
      "config": { "logic": "AND", "rules": [
        { "left": "{{trigger.payload.category}}", "op": "==", "right": "fee" } ] } },
    { "id": "review", "type": "task", "label": "Review fee dispute", "position": {"x": 500, "y": -120},
      "config": { "task_type_id": "<seeded task type id>", "title": "Review {{trigger.payload.ticket_id}}",
                  "assignee": { "mode": "static", "user_id": "<seeded reviewer id>" } } },
    { "id": "to_finance", "type": "webhook", "label": "Send to finance", "position": {"x": 750, "y": -200},
      "config": { "method": "POST", "url": "http://localhost:8000/mock/finance",
                  "headers": { "Content-Type": "application/json" },
                  "body": { "ticket": "{{trigger.payload.ticket_id}}", "reason": "{{nodes.review.output.fields.reason}}" },
                  "max_attempts": 3, "backoff_seconds": 2, "timeout_seconds": 5 } },
    { "id": "log_reject", "type": "webhook", "label": "Log rejection", "position": {"x": 750, "y": -40},
      "config": { "method": "POST", "url": "http://localhost:8000/mock/rejections",
                  "headers": {}, "body": { "ticket": "{{trigger.payload.ticket_id}}", "by": "{{nodes.review.output.completed_by}}" },
                  "max_attempts": 1, "backoff_seconds": 0, "timeout_seconds": 5 } },
    { "id": "to_support", "type": "webhook", "label": "Route to programme support", "position": {"x": 500, "y": 120},
      "config": { "method": "POST", "url": "http://localhost:8000/mock/support",
                  "headers": {}, "body": { "ticket": "{{trigger.payload.ticket_id}}", "student": "{{trigger.payload.student_id}}" },
                  "max_attempts": 3, "backoff_seconds": 2, "timeout_seconds": 5 } }
  ],
  "edges": [
    { "id": "e1", "source": "trigger", "target": "is_fee",     "handle": "next" },
    { "id": "e2", "source": "is_fee",  "target": "review",     "handle": "true" },
    { "id": "e3", "source": "is_fee",  "target": "to_support", "handle": "false" },
    { "id": "e4", "source": "review",  "target": "to_finance", "handle": "complete" },
    { "id": "e5", "source": "review",  "target": "log_reject", "handle": "reject" }
  ]
}
```

The seed script fills in the real ids and runs this graph through `validate_graph()`. Seeding fails if it is invalid.

### Node types and exit handles
| Type | Handles | Output stored at `nodes.<id>.output` |
|---|---|---|
| trigger | `next` | `{}` (payload lives at `trigger.payload`) |
| condition | `true`, `false` (**both required to publish**) | `{ "result": bool }` |
| webhook | `success`, `failure` (failure is optional) | `{ "status_code": int, "body": any, "attempts": int }` |
| task | `complete`, `reject` | `{ "decision": str, "fields": {...}, "completed_by": uuid }` |

**When a taken handle has no edge**, that path ends and the run **succeeds**. The exception is webhook `failure` with no edge: the run **fails** with an error record.

### Condition expressions
- Structured JSON, never parsed text: `{ "logic": "AND" | "OR", "rules": [ rule | group ] }`. Groups can nest.
- A rule is `{ left, op, right }`. Both sides can use templates.
- Operators: `==`, `!=`, `>`, `>=`, `<`, `<=`, `contains`, `starts_with`, `is_empty`.
- Coercion: if both sides parse as numbers, compare as numbers; otherwise compare as strings. `contains` works on strings and lists. `is_empty` is true for `None`, `""`, `[]` and `{}`, and ignores `right`. Conditions use `resolve()`, so a missing path is `None`: `is_empty` is true, and any other comparison with `None` is false (only `!=` is true).

### Templates
- Syntax is `{{path.to.value}}`. Roots: `trigger.payload.*` and `nodes.<node_id>.output.*`.
- Implemented as a regex plus dot-path lookup over the context dict. **No `eval`, no Jinja.**
- Two functions, one rule for missing data:
  - `resolve(path)` returns the value or `None`.
  - `render(value)` walks strings, dicts and lists. If a string is exactly one placeholder, it returns the raw resolved value with its type kept, or `None` if missing. Otherwise it interpolates text, and missing values become `""`.

### Task types (per tenant)
`fields`: `[{ "name": "reason", "type": "text|number|date|single_select|multi_select|file|user", "required": true, "default": null, "options": [] }]`.

On submit, the server builds a Pydantic model from `fields` and validates the form. `file` must be a `files.id` in this tenant; `user` must be an active user in this tenant.

---

## 7. Execution engine

### Example workflow (seed tenant A)

```mermaid
flowchart LR
    T(["Trigger<br/>POST ticket JSON"]) --> C{"Condition<br/>category == fee"}
    C -- true --> R["Task<br/>Review fee dispute"]
    C -- false --> P["Webhook<br/>Route to programme support"]
    R -- complete --> F["Webhook<br/>Send to finance"]
    R -- reject --> D["Webhook<br/>Log rejection"]
```

| Input / action | Nodes visited | Result |
|---|---|---|
| Fee ticket, task still open | T, C, R | `paused`, one open task, no webhook called |
| Reviewer completes | T, C, R, F | `success`, finance receives ticket + reason |
| Reviewer rejects | T, C, R, D | `success`, rejection logged |
| Programme ticket | T, C, P | `success`, no task |

### Workflow lifecycle rules
| Action | Effect on runs |
|---|---|
| Publish v2 / roll back | Only new runs use the new live version. Queued and paused runs finish on the version they started with. |
| Archive | New triggers get 423. Existing queued and paused runs still finish. |
| Restore (M7) | `POST /api/workflows/{id}/restore` sets the workflow `active` again. The live version is unchanged, so the start URL runs the version that was live when it was archived; a never-published workflow stays unpublished (423 `workflow_unpublished`). Audited like any workflow change. |
| Delete | 409 while any run is queued, running or paused. Otherwise cascades to versions, runs, node runs and tasks. |
| Deactivate assignee | Their open tasks go to "Needs reassignment". The run stays paused until an admin reassigns. |
| Suspend tenant | Logins and triggers rejected. The worker skips its runs until reactivated. |

### Run state machine

```mermaid
stateDiagram-v2
    [*] --> queued: trigger accepted and stored
    queued --> running: worker claims run, lease set
    running --> running: node done, follow edge
    running --> queued: webhook retry scheduled
    running --> paused: task node creates task
    paused --> queued: task completed or rejected
    running --> success: path ends
    running --> failed: error with no failure edge
    success --> [*]
    failed --> [*]
```

- **Claim and lease**: `claim_next_run()` commits on its own before any node runs. It sets `status = running`, `locked_until = now() + 60s` and a fresh `lease_token`. The lease covers the slowest single node (webhook timeout is at most 30s per attempt, and retries are rescheduled rather than slept), and every commit extends it.
- **Fenced commits**: each node result is committed with `UPDATE ... WHERE id = :run_id AND lease_token = :token`. A node's output, the run's `current_node_id` and its `context` are written in that one statement and transaction. If 0 rows are updated, another worker has taken over: this worker rolls back and drops the run.
- **Between nodes**, the worker re-checks that the tenant is still active. If it's been suspended, the worker returns the run to `queued` and stops.
- **Crash recovery**: a run still `running` after `locked_until` has passed can be claimed again (with a new token), and continues from `current_node_id`. **Committed progress survives a restart.** A webhook whose response was lost in the crash *can* be sent again, because exactly-once delivery needs the receiver to deduplicate. Requests carry `X-Idempotency-Key: <run_id>:<node_id>` so receivers can.
- **Final output**: when a run ends, `output` is set to the output of the last executed node, along with `finished_at`. On failure, `error` holds `{node_id, message, attempts}`. The sync response and `GET` status return these same fields.
- **Versioning**: a run keeps the `version_id` it started with. Publishing v2 while a v1 run is paused does not affect that run.

### Worker loop

```mermaid
flowchart TD
    A["claim_next_run()"] --> B{"run claimed?"}
    B -- no --> S["sleep 1s"] --> A
    B -- yes --> C["set tenant scope<br/>load version graph + context"]
    C --> D["execute handler for current node"]
    D --> E{"result"}
    E -- advance --> F["save node_run + output<br/>pick edge by handle"]
    F --> G{"next node exists?"}
    G -- yes --> H["fenced commit, extend lease<br/>recheck tenant active"] --> D
    G -- no --> I["status success, set output + finished_at<br/>fenced commit"] --> A
    E -- pause --> J["create task + notification<br/>status paused, commit"] --> A
    E -- retry --> K["status queued<br/>next_attempt_at = now + backoff<br/>commit"] --> A
    E -- fail --> L{"failure edge?"}
    L -- yes --> F
    L -- no --> M["status failed + error, commit"] --> A
```

```sql
-- owned by wf_owner and SECURITY DEFINER: it runs under the role-targeted policies
-- TO wf_owner on workflow_runs (SELECT, UPDATE) and tenants (SELECT). Only wf_worker may execute it.
-- `recovered` (migration 0002, M3) is true when the run was `running` with an expired lease,
-- so the worker can log the recovery; only the claim can tell, since it overwrites that state.
CREATE FUNCTION public.claim_next_run(lease_seconds int)
RETURNS TABLE (run_id uuid, tenant_id uuid, lease_token uuid, recovered boolean)
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
  WITH picked AS (
    SELECT wr.id, wr.status = 'running' AS recovered
      FROM public.workflow_runs wr
      JOIN public.tenants t ON t.id = wr.tenant_id AND t.status = 'active'
     WHERE (wr.status = 'queued'  AND wr.next_attempt_at <= now())
        OR (wr.status = 'running' AND wr.locked_until   <  now())
     ORDER BY wr.next_attempt_at
     FOR UPDATE OF wr SKIP LOCKED
     LIMIT 1)
  UPDATE public.workflow_runs r
     SET status = 'running',
         locked_until = now() + make_interval(secs => lease_seconds),
         lease_token = gen_random_uuid()
    FROM picked
   WHERE r.id = picked.id
  RETURNING r.id, r.tenant_id, r.lease_token, picked.recovered;
$$;
REVOKE ALL ON FUNCTION public.claim_next_run(int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.claim_next_run(int) TO wf_worker;
```

### Code shape (`workflow-engine-backend/app/engine/`)
- `templates.py`: `render(value, context)` and `resolve(path, context)`. Pure.
- `conditions.py`: `evaluate(expr, context) -> bool`. Pure.
- `graph.py`: Pydantic graph models and `validate_graph(graph, tenant_catalogue) -> list[ValidationError]`. Pure apart from the catalogue passed in.
- `traversal.py`: `next_node(graph, node_id, handle) -> str | None`, plus `decide_transition` / `after_decision`, the one place that turns a step result or task decision into the run's next move. Pure; shared by `simulate` and the runner.
- `steps.py`: the handler contract: `StepResult(kind=advance|pause|retry|fail, handle, output, error, input, attempts, retry_in_seconds, task)` and `StepEnv` (run id, signing secret, attempt number, HTTP sender, user lookup), so handlers never reach the DB or network directly.
- `handlers/`: `condition.py` (pure), `webhook.py` (httpx; signs requests with `X-Webhook-Signature`), `task.py` (resolves the assignee and returns a `pause` result). `handlers/__init__.py` dispatches by node type.
- `runner.py`: `execute_run(worker_db, claim, http)` applies results to the DB in the loop above. It is the only engine module that touches the DB. A handler exception fails the run (it is not left to be reclaimed forever).
- The worker (`app/worker/loop.py`) claims, logs recovered claims, and calls `execute_run`; `python -m app.worker` adds signal handling. Idle polling is every 1s (to limit Neon compute) and is not logged.
- `simulate.py`: `simulate(graph, payload, task_decisions, http_stub)` runs a whole graph in memory. Unit tests use it.

The engine never imports FastAPI and never calls the LLM.

### Webhook node details
- **Templates in every field**: method, URL, header values and body.
- **Validate after rendering, before sending**: the method must be one of GET, POST, PUT, PATCH or DELETE; the URL must be absolute `http(s)`; header names and values must be strings. A rendering or validation error fails the attempt with a clear message and isn't retried.
- Requests carry `X-Webhook-Signature` (the tenant's `signing_secret`) and `X-Idempotency-Key: <run_id>:<node_id>`.
- In `node_runs.input`, values of `Authorization`, `Cookie` and any header whose name contains `token`, `key` or `secret` are stored as `***`.
- Attempts 1–5, fixed backoff interval in seconds, timeout 1–30s per attempt.
- A non-2xx response or a timeout counts as a failed attempt. Attempts are counted on the same `node_runs` row. After the last attempt, take `failure` or fail the run.
- A retry doesn't sleep in the worker: the run goes back to `queued` with `next_attempt_at` set, so the worker stays free.

### Task node details
- Static assignee (`user_id`), or dynamic (`template` resolving to a user id or email). A dynamic assignee is checked at run time: active and in this tenant, otherwise the node fails.
- Creating the task, the notification, the `waiting` node_run and setting the run to `paused` happen in **one transaction**.
- The task stores `title` (M5): the node's `title` template rendered once at creation, so the inbox never re-renders it.
- Optional reviewer brief (M7): the task config may carry `instructions` (template text, up to 4,000 characters) and `context`, a list of up to 20 `{ "label", "value" }` pairs where `value` is a template. Both are rendered once when the task opens (text capped at 2,000 characters) and stored on the task as `instructions` and `context`. The reviewer sees only these values, never the run's payload or other nodes' outputs. Their templates are checked by the same reference rules as every other template. Older configs and tasks have empty defaults.
- The task stores `form_schema`, a copy of the task type's fields at creation. The form is shown and validated against that copy, so editing a task type later never breaks open tasks.
- **Decision**: in one transaction, close the task, record the decision and fields as the node output, and mark the node_run `success`. Then:
  - if the chosen handle has an edge, set `current_node_id` to it and the run to `queued`;
  - if not, finish the run (`success`, with `output` and `finished_at` set).
  
  A rejection that is handled (by a reject branch, or by ending there) is a normal `success`. It's not an error.
- If an assignee is deactivated, their open tasks appear in the admin's "Needs reassignment" list. `POST /tasks/{id}/reassign` changes the assignee, sends a notification and writes an audit entry.

### Task pause / resume

```mermaid
sequenceDiagram
    participant W as Worker
    participant DB as PostgreSQL
    participant A as Assignee browser
    participant API as FastAPI

    W->>DB: insert task (open) + notification, run.status = paused
    Note over W,DB: one transaction. The worker moves on and nothing waits in memory.
    A->>API: GET /api/tasks?mine=true (opened from the notification link)
    A->>API: POST /api/tasks/{id}/complete with decision + fields
    API->>DB: SELECT task FOR UPDATE
    alt wrong user, task closed, or invalid fields
        API-->>A: 403 / 409 / 422
    else valid
        API->>DB: close task, save output, then queue successor OR finish run (one transaction)
        API-->>A: 200 with task and run status
    end
    W->>DB: if queued, claim_next_run continues on the same version
```

---

## 8. API trigger

```mermaid
sequenceDiagram
    autonumber
    participant C as External caller
    participant API as POST /hooks/tenant_id/hook_token
    participant DB as PostgreSQL
    participant W as Worker

    C->>API: JSON body + Idempotency-Key, mode=sync or async
    API->>DB: txn 1: set scope, check tenant active and workflow live
    API->>DB: rate_counters upsert for current minute
    alt over the tenant's limit
        API-->>C: 429 + Retry-After
    end
    API->>DB: INSERT run (queued, live version) ON CONFLICT DO NOTHING, audit row
    API->>DB: COMMIT txn 1 (run now visible to workers, counter lock released)
    alt key already used, same payload hash
        API-->>C: existing run (200 or 202)
    else key already used, different payload
        API-->>C: 409
    end
    alt async
        API-->>C: 202 run_id + status_url
    else sync
        W->>DB: claims and executes
        API->>DB: poll every 200ms, each a fresh short scoped transaction, up to SYNC_WAIT_SECONDS (30)
        API-->>C: 200 final status + output, or 202 if paused or still running
    end
```

**Authentication**: the unguessable `hook_token` (32 random bytes) authenticates inbound calls, as in Zapier and n8n webhook URLs. The access-log filter masks it. The `signing_secret` is used only for **outbound** signing: using one secret both ways would let any receiver forge triggers. `scripts/trigger.py` sends demo calls (sync, async, duplicate key, burst for 429).

**Idempotency decision** is a pure function used by the trigger service, so it can be unit-tested. `decide_idempotency(existing_run | None, payload_hash) -> CREATE | RETURN_EXISTING | CONFLICT` returns CREATE when there is no existing run, RETURN_EXISTING when the hashes match, and CONFLICT otherwise. The unique index is what makes it hold under concurrency.

**Payload hash (M4)**: `payload_hash` is the SHA-256 hex digest of canonical JSON, `json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)` encoded as UTF-8. Key order and whitespace therefore never cause a false 409.

**Poll token (decided, M4)**: `poll_token = base64url(HMAC-SHA256(POLL_TOKEN_SECRET, run_id))` without padding. Nothing is stored (`workflow_runs.poll_token_hash` was dropped in migration 0003), so a duplicate trigger returns the **same working token**: the caller is often retrying because the original response was lost. The status route recomputes and compares in constant time. Rotating `POLL_TOKEN_SECRET` invalidates every outstanding token.

**Sync mode**: returns the final result (200) when the run ends within `SYNC_WAIT_SECONDS`. A run that pauses at a task, or is still running at the deadline, returns 202 with `status: paused|running` and the polling details. It is never presented as a final result. Callers who expect human steps should use async.

**Sync wait cap (decided, M4)**: endpoints are sync, so each waiting sync call holds one threadpool thread for up to `SYNC_WAIT_SECONDS`. A per-process semaphore caps concurrent sync waits at `SYNC_MAX_CONCURRENT` (default 20). When it's full, the trigger still stores the run and returns 202 immediately (logged as `trigger.sync_wait_skipped`), the same as a sync call that didn't finish in time, so sync callers can't starve the API. A sync run that pauses returns 202 at once rather than waiting out the deadline.

**Other M4 details**: `mode` defaults to `async`. The 423 codes are `tenant_suspended`, `workflow_archived` and `workflow_unpublished`; 409 is `idempotency_conflict`; 429 is `rate_limited` with `Retry-After` (seconds to the next minute window). A rejected trigger rolls back its rate-counter increment. The access-log filter and the unhandled-error log mask the hook token (`/hooks/<tenant>/***/...`), and httpx's own request logging is silenced because outbound webhook URLs may carry credentials.

**Scaling (1 lakh calls at once):** the trigger does only a rate-limit check plus one insert, so it stays cheap. Excess traffic gets 429 per tenant. Runs wait in Postgres, and workers scale out because `SKIP LOCKED` stops two workers claiming the same run. Next steps are a broker with an outbox, and partitioning the run tables. Actual throughput needs a load test.

---

## 9. API contract

### 9.1 Frontend ↔ backend contract

```mermaid
flowchart LR
    subgraph FE["workflow-engine-frontend"]
        P["Pages + components"] --> Q["TanStack Query hooks"]
        Q --> C["api/client.ts<br/>fetch + Bearer token"]
        T["api/schema.d.ts<br/>generated types"] -.-> C
    end
    subgraph BE["workflow-engine-backend"]
        R["FastAPI routers /api/*"]
        O["/openapi.json"]
    end
    C -- "HTTPS JSON, Authorization: Bearer JWT" --> R
    O -. "npm run gen:api" .-> T
```

| Concern | Rule |
|---|---|
| Base URL | Frontend reads `VITE_API_BASE_URL` (default `http://localhost:8000`). All app routes live under `/api`. Trigger routes `/hooks/*` are for external callers, not the frontend. |
| CORS | Backend allows only origins in `CORS_ORIGINS` (default `http://localhost:5173`), with `Authorization` and `Content-Type` headers. |
| Auth | `POST /api/auth/login` returns `{ access_token, user }`. It is the **one login endpoint** for tenant users and platform admins (M1). The JWT carries `typ: "tenant" \| "platform"`. Tenant tokens carry `user_id` and `tenant_id`. Platform tokens carry the platform admin id and no `tenant_id`, and are accepted **only** on `/api/platform/*` and `GET /api/auth/me`; tenant tokens are rejected on `/api/platform/*`. `GET /api/auth/me` returns the caller for either token kind (`kind: "tenant_user" | "platform_admin"`), so the client can restore a session after a reload (M1). Login has no tenant input, so `users.email` is unique across all tenants. The frontend keeps the token in memory plus `sessionStorage` and sends it as `Authorization: Bearer`. A 401 sends the user back to `/login`. No cookies, so no CSRF handling is needed. |
| Types | The backend's Pydantic schemas are the single definition. The frontend regenerates `src/api/schema.d.ts` from `/openapi.json` whenever the API changes. Don't hand-write duplicate types. |
| Errors | Every non-2xx response uses the shared error shape below. The frontend shows `message` and maps `details` to form fields. |
| Links | The backend stores relative links in notifications (`/tasks/{id}`). The frontend router resolves them. The backend never needs the frontend's URL. |
| Files | Upload with `POST /api/files` (multipart), then send the returned id in the task form. Downloads go through `GET /api/files/{id}` with the token; CORS exposes `Content-Disposition` so the client can keep the original filename. |
| Versioning | One API version for v1. Breaking changes mean regenerating the types and fixing compile errors in the same commit. |

### 9.2 Endpoints

All errors use this shape: `{ "error": { "code": "string", "message": "string", "details": [ { "field": "string", "message": "string" } ] } }`.

- `details` is empty unless the error concerns specific fields. `field` is the dotted path inside the request, without FastAPI's `body`/`query`/`path` prefix (for example `email` or `fields.reason`).
- Request validation failures return 422 with `code: "validation_error"`. Unknown routes return 404 `not_found`, wrong methods 405 `method_not_allowed`, and unhandled errors 500 `internal_error` with a generic message (the cause is logged, never returned).
- The shape is the `ErrorResponse` schema in OpenAPI, so the frontend's generated types include it.

### Core endpoints

**1. Trigger** `POST /hooks/{tenant_id}/{hook_token}?mode=async|sync`
- Headers: `Content-Type: application/json`, optional `Idempotency-Key`
- Body: any JSON object, available as `{{trigger.payload.*}}`
- `202` (async, or sync that paused, timed out or found the sync-wait cap full): `{ "run_id", "status", "status_url", "poll_token" }`. `poll_token` is derived from the run id with `POLL_TOKEN_SECRET` (§8), so a duplicate trigger returns the same token; nothing is stored.
- `200` (sync, finished): `{ "run_id", "status": "success|failed", "output", "error" }`
- Errors: `404` unknown hook (or another tenant's) · `409` idempotency key reused with a different payload · `422` body not a JSON object · `423` tenant suspended or workflow archived/unpublished · `429` rate limit

**2. Task completion** `POST /api/tasks/{task_id}/complete` (session JWT)
- Body: `{ "decision": "complete" | "reject", "fields": { ... } }`
- `200`: `{ "task": { "id", "status" }, "run": { "id", "status" } }`
- Errors: `403` not the assignee · `404` not found or other tenant · `409` task already closed · `422` field validation (per-field details)

**3. Run status**
- **External callers**: `GET /hooks/{tenant_id}/{hook_token}/runs/{run_id}` with the header `X-Poll-Token: <poll_token>`. The server checks together that the tenant matches, the hook token's workflow is the run's workflow, and the poll token matches the HMAC of the run id.
  - `200`: `{ "run_id", "status", "output", "error", "created_at", "finished_at" }`. Step history is never exposed externally.
- **UI**: `GET /api/runs/{run_id}` (session, tenant users)
  - `200`: `{ "id", "workflow_id", "version_no", "status", "input_payload", "output", "error", "created_at", "finished_at", "steps": [ { "seq", "node_id", "node_type", "status", "input" (redacted), "output", "attempts", "error", "started_at", "finished_at" } ] }`
- Errors: `404` for missing, other-tenant or wrong-token runs (never 403, so it doesn't reveal that the run exists)

### Everything else
| Area | Endpoints |
|---|---|
| Health | `GET /api/health` returns `{ "status": "ok" }`. Static application check, no DB access, not logged. |
| Auth | `POST /api/auth/login`, `GET /api/auth/me` |
| Platform | `GET/POST /api/platform/tenants`, `POST /api/platform/tenants/{id}/suspend`, `.../activate`, `DELETE /api/platform/tenants/{id}` |
| Settings | `GET/PATCH /api/settings` (timezone, signing secret, rate limit) |
| Users | `GET/POST /api/users`, `PATCH /api/users/{id}`, `POST /api/users/{id}/deactivate` |
| Task types | `GET/POST /api/task-types`, `PATCH/DELETE /api/task-types/{id}` |
| Overview | `GET /api/overview` (admin landing page, M7) |
| Workflows | `GET/POST /api/workflows`, `GET/PATCH/DELETE /api/workflows/{id}`, `POST .../duplicate`, `POST .../archive`, `POST .../restore`, `PUT .../draft`, `POST .../validate`, `POST .../publish`, `GET .../versions`, `POST .../rollback {version_id}` |
| Runs | `GET /api/workflows/{id}/runs?status=&page=`, `POST /api/workflows/{id}/runs` (manual run, below), `GET /api/runs/{id}` |
| Tasks | `GET /api/tasks?mine=true&status=open`, `GET /api/tasks/{id}`, `POST .../complete`, `POST .../reassign`, `GET /api/tasks/needs-reassignment` |
| Files | `POST /api/files` (multipart), `GET /api/files/{id}` (tenant-checked) |
| Notifications | `GET /api/notifications`, `POST /api/notifications/{id}/read` |
| Audit | `GET /api/audit-logs?entity=&actor_type=&actor_id=&from=&to=` |
| AI | `GET /api/ai/status`, `POST /api/ai/sessions`, `GET /api/ai/sessions/{id}`, `POST /api/ai/sessions/{id}/messages`, `POST /api/ai/sessions/{id}/accept`, `DELETE /api/ai/sessions/{id}` (discard). Admin only; details in §10. |
| Dev only | `POST /mock/{name}?fail_first=N` echo receiver for demos |

**M5 contract notes**
- Roles: every tenant route needs a tenant token. Admin-only: settings, user changes, task types, workflows, runs, audit, reassignment, `GET /api/tasks?mine=false`. Any tenant user: `GET /api/users` (task forms have user pickers), own tasks and notifications, file upload and download.
- `GET /api/settings` returns `signing_secret_masked` (last 4 characters). `PATCH /api/settings` with `rotate_signing_secret: true` returns the new `signing_secret` in that response only.
- `PUT /api/workflows/{id}/draft` saves any JSON object and returns `{ workflow, issues }`; `POST .../publish` returns 422 `invalid_graph` with one detail per issue. New workflows start with a draft holding a single trigger node.
- Workflow responses include `hook_path` (`/hooks/{tenant_id}/{hook_token}`) for the builder's webhook URL.
- `VersionOut.graph` is typed with the engine's `Graph` model (OpenAPI components `Graph`, `TriggerNode`, `ConditionNode`, `WebhookNode`, `TaskNode`, …), so the frontend's node and config types are generated. `draft_graph` and `PUT .../draft` stay an untyped object, because drafts may be incomplete; the builder edits drafts using the generated `Graph` types.
- Task decisions: `complete` enforces required fields; `reject` checks the types of whatever fields are sent but requires none. Error codes: 403 `not_assignee`, 409 `task_closed` or `run_not_waiting`.
- Deleting a task type returns 409 `task_type_in_use` while tasks or a live version reference it. Users cannot change their own role or deactivate themselves (409 `self_lockout`). Emails are unique across users and platform admins (409 `email_taken`).
- `POST /api/files` takes `multipart/form-data` with a `file` field (FastAPI `UploadFile`), capped at 10 MB (413). A request without the field, including a non-multipart body, is a 422 `validation_error` on `file`. Files are stored at `UPLOAD_DIR/{tenant_id}/{file_id}` under a sanitised base name.
- **Manual run (M7, approved)** `POST /api/workflows/{id}/runs` (admin session, optional `Idempotency-Key` header), body `{ "payload": { ... } }`. It starts the **live** version through the same trigger service as `/hooks/...`: tenant and workflow checks, the per-tenant rate limit, idempotency on (tenant, workflow, key), the committed queued run and its audit entry, whose actor is the signed-in user. Runs are always async. `202`: `{ "run_id", "status", "version_no", "created" }` (`created: false` when the key matched an earlier run). No hook token or poll token is returned; the UI follows the run with `GET /api/runs/{id}`. Errors as the trigger: `404` unknown or other-tenant workflow · `409` key reused with a different payload · `423` `workflow_unpublished` / `workflow_archived` · `429` rate limit. The builder and the workflow list send one key per submission and reuse it when that submission is retried.
- **Condition explanation (approved, additive)** Each step in `GET /api/runs/{id}` carries `explanation`, null except for a finished condition step. It is computed on read by `conditions.explain` from the step's recorded `input` (the rule tree with every template already resolved to the value the run compared) and `output.result`: `{ logic, result, rules: [ { left, op, right, result } | group ] }`, nested as authored. Rules are re-compared with the engine's own `compare` in the same short-circuit order; a rule the evaluator never reached has `result: null`. Recorded values are never rendered again. If the replay does not reproduce the recorded result, `explanation` is null. Nothing new is persisted, and it holds no data the step's `input` does not already expose.
- **Product experience (M7, approved)**, read-only additions plus restore; no new tables:
  - `GET /api/overview` (admin, `getOverview`): workflow totals (all, published, archived), run counts by status, open tasks and tasks needing reassignment, seven days of activity bucketed in the tenant's timezone, and the eight most recent runs. Every number is one aggregate query under RLS.
  - `GET /api/workflows` items add `runs` (`total`, `success`, `failed`, `paused`, `active`) and `last_run` (`id`, `status`, `created_at`), computed in two grouped queries for the whole list.
  - `POST /api/workflows/{id}/restore` (admin, `restoreWorkflow`): see the lifecycle table in §7. Restoring an active workflow is a no-op.
  - Run summaries and details add `source`: `manual` (the Run button) or `http` (the start URL), read from the run's creation audit entry; `null` when no entry exists.
  - Task summaries add `workflow_id`, `workflow_name` and `context`; task details add `instructions`, `decided_by_name` and `outcomes`: for `complete` and `reject`, the label of the step that follows in the run's pinned version, or `null` when the run ends there. Members still see only their own tasks.
  - Validation messages name steps by id (stable for tools and M8); the builder replaces each id with the step's label when it shows them.
- `/mock/{name}`: the first `fail_first` calls carrying the same `X-Idempotency-Key` (one webhook node of one run) return 503, later ones 200; counters are in memory.

---

## 10. AI-assisted creation (AI Architect, M8)

AI Architect turns a plain-English description into a workflow proposal through conversation. It asks for missing business decisions, shows the proposal on the canvas, applies requested changes and saves an accepted proposal as an **unpublished draft**. Publishing stays a separate human action in the builder, and nothing in AI Architect runs a workflow.

```mermaid
sequenceDiagram
    participant U as Tenant admin
    participant API as /api/ai
    participant S as ai_service
    participant G as LangGraph agent
    participant LLM as Groq or Gemini
    participant V as validate_graph()

    U->>API: message
    API->>S: send_message (admin, own session)
    S->>G: invoke(request, load, store)
    G->>S: load_context: session, users + task types under RLS, then commit
    G->>LLM: system prompt + catalogue + spec + history + previous proposal
    LLM-->>G: clarification | proposal | unsupported (JSON Schema)
    G->>V: proposal graph, same validator and catalogue as publishing
    alt invalid or malformed
        G->>LLM: exact problems, one repair call
        G->>V: validate again
    end
    G->>S: store_proposal: append turn, keep last valid proposal (revision check)
    API-->>U: conversation + latest valid proposal
    U->>API: accept: revalidate against the current catalogue, create draft
    U->>U: open the builder, review, publish
```

### Agent (`app/ai/agent.py`)
One LangGraph `StateGraph`, compiled once at import and invoked per message:

| Node | Does |
|---|---|
| `load_context` | Loads the session (owner and tenant checked), the tenant catalogue and history through the service's callback, then **commits**, so no transaction is open during the model call. |
| `generate_response` | One model call with the system prompt, the last 24 messages and the new request. |
| `validate_proposal` | Parses the reply with Pydantic (`ModelReply`). For a proposal: converts it to the stored graph shape (`to_graph`), lays it out and runs `validate_graph()` with the tenant catalogue, plus "at least one step after the trigger". Each rejected generation logs one `ai.validation_failed` line with its stage and first field path. |
| `repair_proposal` | Sends the exact problems back once, with field paths in the reply's own shape (`graph.nodes.2.task.title`), after the rejected reply, so the model fixes only those points. An empty, cut-off or non-JSON reply instead gets a short "answer again" instruction and no fake assistant turn. The model fixes technical errors or asks a clarification when a business decision is missing. |
| `store_proposal` | Appends the user and assistant messages. Only a valid proposal replaces `last_proposal`; after a failed repair the turn is stored as `invalid` with its problems (kept for diagnosis, not shown in the chat) and the previous proposal is kept. The chat message says whether a previous proposal exists; the page offers **Try again**, which sends a short retry message because the conversation already holds the request and answers. |

Routing is deterministic: `validate_proposal` goes to `store_proposal` when there are no problems or two generations were made, otherwise to `repair_proposal`. A turn makes one model call, at most two. Accept, discard and publish make none. Dependencies (provider, `load`, `store`) arrive through LangGraph's runtime context, so the agent holds no database session and the services keep all database access. There is no checkpointer: Postgres (`ai_sessions`) is the only state store.

### Structured output
- The model returns one JSON object: `clarification {message, questions[{field, question, options[]}]}`, `proposal {message, name, summary, graph}` or `unsupported {message}`.
- **Model-facing shape (approved change, Dec 2026).** The reply schema is closed: every object lists all its keys as required with `additionalProperties: false`, which keeps the contract unambiguous and also satisfies Groq's strict mode. Each node has `id`, `type`, `label` and one config section named after its type (`condition`, `webhook` or `task`; the others null). Free-form maps become lists (`headers` and `body` as `[{name, value}]`), and conditions are `rules` plus one level of `groups`, which needs no recursive schema. Task form and user ids are enums of the tenant's ids, so the decoder cannot produce an invented id. `to_graph()` converts the reply into the canonical graph and `from_graph()` shows a stored proposal back in the reply shape; the engine's `Graph` model and `validate_graph()` remain the only workflow rules. Webhook bodies from AI are flat JSON objects; deeper bodies and deeper condition nesting are edited in the builder. Positions are not requested: a deterministic left-to-right layout (column = longest path from the trigger; rows by branch, true/complete above false/reject; parents centred on their branches) places every node without overlaps.
- Providers (`app/ai/providers.py`): Groq chat completions with `response_format: json_schema` in best-effort mode (`GROQ_STRICT_OUTPUT=true` turns on strict mode; in a Dec 2026 sample with gpt-oss-20b every strict call still failed Groq's schema check, against 1 in 4 best-effort calls) and Gemini `generateContent` with `responseMimeType: application/json` and `responseJsonSchema`. Temperature 0.2. Output budget `AI_MAX_OUTPUT_TOKENS` (default 8192; reasoning models think inside it). Timeouts from `AI_TIMEOUT_SECONDS` (default 45). Each call returns a `Completion` (data, finish reason, token counts).
- An unusable reply is classified, not just "malformed": `empty`, `truncated` (`finish_reason` `length` / `MAX_TOKENS`), `invalid_json`, `no_content`, or `schema_mismatch`. Groq's 400 `json_validate_failed` carries the rejected output; when it is a JSON object the agent validates it itself, so the repair names the exact fields. With an empty `failed_generation` the model produced no answer at all (observed with gpt-oss-20b, Dec 2026).
- "Me" in the conversation is the signed-in admin: the prompt data includes `current_user`.
- NVIDIA: `POST {NVIDIA_BASE_URL}/chat/completions` with `response_format: json_schema`, `stream: false`, `max_tokens` = `AI_MAX_OUTPUT_TOKENS` and `reasoning_effort` = `NVIDIA_REASONING_EFFORT` (`none`, `low`, `high`; the API defaults to `high`, the app to `low`). Reasoning arrives in `reasoning_content` and is ignored; `content` holds the JSON. `NVIDIA_REQUESTS_PER_MINUTE` (default 40, the account limit) is enforced before each call per API process: a call over the limit fails at once as `rate_limited`, so the chain moves to the next model. A 202 (result still pending) counts as a timeout.
- **Task form selection** is prompt-guided and validator-enforced: the prompt asks the model to list each human responsibility, match it to a form by name, field names, types and options, use a clear single match without asking, ask when several fit, and when none fits say which step lacks a form, suggest its fields and ask an administrator to create it. The catalogue is reloaded every turn, so a form created mid-conversation is offered (and added to the schema's id enum) on the next message. `validate_graph()` still rejects any id outside the tenant catalogue.

### Tenant context and security
- Tenant and user come only from the verified token. AI routes are admin only (the same permission as workflow authoring); sessions are additionally filtered by `created_by`, so colleagues and other tenants get 404.
- The prompt holds: active users (id, name, email, role), task types (id, name, field names, types, required, options), the node/operator/template spec, the conversation and the previous proposal. **Never**: password hashes, secrets, tokens, run payloads, files, other workflows or other tenants (RLS makes them unreadable here).
- Tenant data and the previous proposal sit in marked `<data>` / `<proposal>` blocks and the prompt says to treat them as data. Enforcement does not rely on the prompt: every id is checked against the catalogue by `validate_graph()`, so an id from another tenant can never become a proposal or a draft.
- The model has no tools: it cannot publish, run, call URLs, query the database or manage users.

### Persistence, concurrency and acceptance
- `ai_sessions` (migration `0005` adds `revision` and `updated_at`): `messages` holds the turns (`role`, `kind`, `content`, `questions`, `issues`, `created_at`), `last_proposal` the latest **valid** proposal, `workflow_id` the accepted draft. A session starts without a workflow.
- A turn stores only if `revision` still matches the value read before the model call; otherwise 409 `conversation_changed` and nothing is written, so concurrent messages never interleave. Provider failures store nothing, so the same message can be retried.
- **Accept** locks the session row. If `workflow_id` is set it returns that workflow (`created: false`); otherwise it revalidates `last_proposal` against the **current** catalogue (users and task types may have changed), returns 422 `invalid_graph` with details if anything is stale, and creates the workflow and sets `workflow_id` in one transaction. The workflow insert is audited (`create`, actor = the admin). Further messages on an accepted session return 409 `already_accepted`.
- **Discard** deletes the session and proposal only; a draft already created is untouched.

### Failures
| Situation | Response |
|---|---|
| No key for the selected provider | The rest of the app works. `GET /api/ai/status` reports `available: false`; messages return 503 `ai_not_configured`; the page shows a notice. |
| Timeout, rate limit, outage, rejected key | The same call goes to the next model in the chain: `AI_PROVIDER`'s model and its fallback model, then each other provider in `AI_PROVIDER_ORDER` (default `groq,gemini,nvidia`: Groq `openai/gpt-oss-120b`, Gemini, NVIDIA) that has a key. The failed model cools down: the provider's `Retry-After` or Groq's request/token reset headers, else 30 s for rate limits and outages, 60 s for timeouts, 5 min for a rejected key (at most 5 min), per API process. Once it has cooled down it is preferred again (`ai.provider_recovered`). Each call reaches each ready model at most once, and when every model is cooling down the call fails at once. Logged as `ai.provider_fallback` (provider, model, reason, provider error code, `cooldown_s`, `elapsed_ms`, next model). Only when no model can answer: 504 `ai_timeout`, 429 `ai_rate_limited` or 503 `ai_unavailable`, saying the conversation is saved and roughly when to retry; nothing is stored, so the same message can be resent. Provider bodies are never passed on (they may echo the prompt). |
| Empty, cut-off, non-JSON or schema-breaking reply | Counts as a technical problem: one repair call, then an `invalid` turn. |
| Valid JSON, invalid graph after repair | `invalid` turn listing the problems; previous proposal kept. |

Logs: `ai.turn_completed` (session id, provider and model that answered, outcome, generations, repairs, issue count, finish reason, input and output tokens, duration), `ai.validation_failed` WARNING per rejected generation (attempt, `stage` = `provider_output` / `response_schema` / `graph_conversion` / `graph_validation`, `error_type`, first `field` path, `actual_type`, provider error code, finish reason, issue count, `repair_scheduled`), `ai.generation_failed` (reason code and provider error code), `ai.proposal_accepted` (session and workflow ids). Prompts, messages, replies, field values, URLs and keys are never logged.

### Graph validation (one validator for both the builder and the AI)
1. **Schema**: a Pydantic discriminated union on `type`. Unknown types or bad config give field-level errors, such as `webhook "to_finance": timeout_seconds must be 1–30`.
2. **Structure**:
   - Node ids are unique, and there is exactly one trigger.
   - Edges point to existing nodes and use valid handles for the source type.
   - Each handle has at most one edge (no fan-out), and there are no cycles.
   - Every node is reachable from the trigger.
   - Conditions have both `true` and `false` edges.
   - Every condition rule names a field to check (`left` not blank) and, unless the operator is `is_empty`, a value to compare with. An empty or half-filled condition cannot be published (M7 fix; drafts may still be saved).
3. **References**:
   - `task_type_id` and static assignees belong to this tenant, and assignees are active.
   - Template paths start with `trigger.payload` or `nodes.<id>.output`, where `<id>` **dominates** the node: every path from the trigger to the node passes through `<id>`. Branches may converge (two edges into one node), so being an ancestor on one route is not enough. Graphs are small, so it's computed with the standard dominator fixpoint.
4. **Config**: http(s) URLs and allowed methods (when not templated; templated values are checked again after rendering), attempts 1–5, timeouts 1–30s, valid operators.

Drafts can be saved while invalid. **Publishing requires a valid graph.**

---

## 11. Directory structure

Two separate projects. They are developed and run independently, and packaged together in one ZIP for delivery.

Modules are grouped by business domain, following the code-organisation rules in `CLAUDE.md`.

```
workflow-engine/                   # repo / ZIP root (no code here)
├── README.md                      # overview, links to both READMEs, start order: backend then frontend
├── docs/ARCHITECTURE.md
│
├── workflow-engine-backend/          # Python project, own pyproject (one git repo at root, no nested .git)
│   ├── app/
│   │   ├── main.py                # FastAPI app, CORS, routers, error handlers
│   │   ├── core/                  # config, security (JWT, bcrypt, HMAC), db (engines, tenant_session, platform_session), errors, audit hook, redaction
│   │   ├── models.py              # SQLAlchemy models, all tables in one module
│   │   ├── schemas/               # Pydantic API schemas (source of the OpenAPI spec): common (health, errors, RunStatus),
│   │   │                          # auth, administration, platform, workflows (incl. runs), tasks (incl. task types,
│   │   │                          # notifications, files), hooks, ai (M8)
│   │   ├── api/                   # router.py (/api prefix), deps.py; auth, administration (users, settings, audit),
│   │   │                          # platform, workflows (incl. run history), tasks (incl. task types, notifications, files),
│   │   │                          # hooks, mock (dev), ai (M8). Health is registered in main.py
│   │   ├── services/              # business rules and transactions: trigger_service (incl. rate limit), workflow_service
│   │   │                          # (incl. run history), task_service (incl. notifications), task_forms, task_type_service,
│   │   │                          # user_service, tenant_service, file_service, audit_service, auth_service
│   │   ├── engine/                # templates, conditions, graph (validator), traversal, handlers/, runner, simulate
│   │   ├── worker/                # loop.py (claim, recover, idle sleep), __main__.py (signals, start/stop)
│   │   └── ai/                    # context.py (tenant catalogue), prompts.py, agent.py (LangGraph), providers.py (Groq, Gemini)
│   ├── migrations/                # Alembic: tables, RLS policies, claim_next_run()
│   ├── scripts/                   # db_bootstrap.py (roles + databases on Neon), seed.py (demo tenants), trigger.py (demo trigger calls)
│   ├── tests/
│   │   ├── unit/                  # test_conditions, test_traversal (simulate), test_idempotency (decide_idempotency), templates, validator
│   │   └── integration/           # idempotency concurrency, RLS fail-safe, tenant delete, task double-submit
│   ├── pyproject.toml
│   ├── .env.example               # DATABASE_URL (Neon owner URI; role URLs derived, §4), JWT_SECRET, CORS_ORIGINS, LOG_LEVEL,
│   │                              # AI_PROVIDER, GROQ_API_KEY, GROQ_MODEL, GEMINI_API_KEY, GEMINI_MODEL, AI_TIMEOUT_SECONDS (M8), POLL_TOKEN_SECRET, SYNC_WAIT_SECONDS, SYNC_MAX_CONCURRENT (M4);
│   │                              # optional: JWT_EXPIRE_MINUTES, UPLOAD_DIR, DATABASE_URL_* / TEST_DATABASE_URL_* overrides
│   └── README.md
│
└── workflow-engine-frontend/                 # TypeScript project, own package.json
    ├── src/
    │   ├── api/                   # client.ts (fetch, token, 401, upload/download), schema.d.ts (generated), types.ts (aliases)
    │   ├── components/            # AppShell (sidebar, role guards), ui.tsx (shared controls), icons.tsx
    │   ├── features/              # one folder per feature, each with api.ts (query hooks) and its pages:
    │   │                          # auth, overview (admin landing page), workflows (list, run history, execution map,
    │   │                          # run dialog), builder (canvas, nodes, config panel), tasks (inbox, task review,
    │   │                          # dynamic form, notifications), admin, platform, ai (M8)
    │   ├── lib/                   # utils.ts (formatting, error mapping), theme.ts (light/dark/system)
    │   └── router.tsx             # routes; the builder chunk is lazy-loaded
    ├── package.json               # scripts: dev, build, gen:api, lint
    ├── .env.example               # VITE_API_BASE_URL
    └── README.md
```

### Frontend pages
| Route | Content |
|---|---|
| `/login` | Email + password |
| `/platform/tenants` | Super admin: list, create (with first admin), suspend, delete |
| `/overview` | Admin landing page: totals, seven-day activity, status split, recent runs, tasks waiting for people, per-workflow summary |
| `/workflows` | Active and Archived views with search; state, live version, latest run, run counts; Open, Run, Run history, and a menu for rename, duplicate, archive or restore, delete |
| `/workflows/:id` | React Flow canvas, node palette, config side panel, Save draft / Validate / Publish, versions dropdown + Rollback, webhook URL |
| `/ai-architect?session=` | AI Architect (admins): centred prompt with examples, then chat (left) beside the read-only proposal on the run-history canvas (right), with step inspector, validation status, Accept as draft and Discard. Chat and Preview tabs below 1024px. The session id in the URL resumes the conversation after a reload |
| `/workflows/:id/runs`, `/runs/:id` | Run list with status filter, source, completion and duration; run detail with the execution path drawn read-only on the run's own version (green succeeded, red failed, amber paused, blue running, grey not run), steps in order, webhook calls, task decisions and the original request |
| `/tasks`, `/tasks/:id` | Inbox beside the selected task on wide screens, separate views on small ones; review page with overview, request details, instructions, the form, decisions with their real next steps, and the outcome once decided |
| `/admin/users`, `/admin/task-types`, `/admin/settings`, `/admin/audit` | Tenant admin pages; "Needs reassignment" sits on the users page |

**Builder operations** (all required by the brief):
- drag a node type from the palette onto the canvas
- connect handles to draw edges, and select and delete edges
- delete nodes (not the trigger)
- move nodes, and reconnect edges to reorder steps

Save stores positions and edges in `draft_graph`, and reopening restores them exactly. Execution follows edges only, never screen position.

Notifications: a bell in the header that polls `/api/notifications` every 15s.

---

## 12. Seed data (`python -m scripts.seed`)

| Tenant | Users | Workflows |
|---|---|---|
| **Greenfield College Support** | admin, 2 reviewers | **Ticket routing**: the example in §7 (condition + task + 3 webhooks). **Refund request**: webhook to `/mock/refund?fail_first={{trigger.payload.fail_first}}` with 3 attempts. `success` → notify webhook; `failure` → manual-review task. Demo two runs: `fail_first=2` (succeeds on attempt 3) and `fail_first=9` (attempts run out, so it takes the failure branch). |
| **Acme HR** | admin, 2 managers | **Leave approval**: condition `days > 3 AND type != sick` → manager task → webhook, otherwise auto-approve webhook. **Onboarding**: webhook (create account) → task (IT checklist, with file + user picker fields) → webhook. |

Each tenant gets 2 task types, a published version of each workflow, a few finished runs and one paused run. This covers every node type, the API trigger and the task flow.

---

## 13. Tests (must pass; paste the output into the README)

| Requirement | Test |
|---|---|
| Condition evaluation | All 9 operators, number vs string coercion, missing paths, nested AND/OR |
| Node traversal | `simulate` the ticket graph for all 4 scenarios; webhook failure with and without a failure edge; retry count |
| Idempotency (unit) | `decide_idempotency`: no existing run → CREATE; same hash → RETURN_EXISTING; different hash → CONFLICT. Keys are scoped by tenant and workflow, so the same key on another workflow → CREATE. |
| Idempotency (integration) | Two threads, same key → exactly one run; same key, different payload → 409 |
| Optional: templates | Raw type kept, interpolation, missing value |
| Optional: validator | Missing false edge, second trigger, cycle, dangling edge, other tenant's assignee, reference to a node that doesn't dominate (converging branches) |
| Recommended: RLS (proves the fail-safe claim) | No scope → 0 rows and insert fails; tenant A cannot read B; pooled connection reused across A and B |
| Optional: task | Double submit → one 200 and one 409; a reject with no outgoing edge finishes the run as `success` |
| Recommended: tenant delete | Delete A (with files); B's rows and files are intact |

---

## 14. Build order (each step done = works end to end)

Backend milestones (M1–M6) can be fully checked with curl and pytest before the frontend exists. Run the frontend against the real backend once M5 is done.

- [ ] **M0 Scaffold both projects**: `workflow-engine-backend` (pyproject, FastAPI hello, CORS, Compose db) and `workflow-engine-frontend` (Vite + React + TS, router, API client, `gen:api` script). The frontend can call `GET /api/health`.
- [ ] **M1 DB + tenancy**: roles (incl. `wf_worker`), models with composite FKs, migrations, RLS, `claim_next_run` (revoked from PUBLIC), JWT login, `tenant_session` with the `after_begin` scope hook, and the targeted tenant delete. The RLS and tenant-delete tests pass.
- [ ] **M2 Engine**: templates, conditions, validator, traversal, handlers, simulate. Unit tests pass.
- [ ] **M3 Runner + worker**: `execute_run`, worker loop, retries, pause.
- [ ] **M4 Trigger API**: hooks, rate limit, idempotency (`decide_idempotency` + unique index), commit-before-wait sync, async, poll token, run status. Idempotency unit and integration tests pass.
- [ ] **M5 Workflows + tasks API**: CRUD, draft/publish/rollback, task types, task complete/reassign, notifications, files, audit, platform routes.
- [ ] **M6 Seed script** plus `scripts/trigger.py`. Full ticket flow works with curl.
- [ ] **M7 Frontend**: run `gen:api`, then build login, workflows, builder, runs, tasks and admin pages against the running backend.
- [ ] **M8 AI Architect**: LangGraph agent with Groq/Gemini providers, `/api/ai` (clarify, propose, modify, validate, accept to draft, discard), the `/ai-architect` page.
- [ ] **M9** A README in each project (setup, env, run; the backend one also covers seed and tests with output), a root README with start order, `.env.example` in both, a fresh-clone run of each, and one zip without `node_modules`, `.venv`, `dist` or `.env`.
- [ ] **M10** Architecture PDF (8–12 pages), then rehearse the 15–20 min demo.

### Demo script (about 17 min)
1. Tenant creation (2 min)
2. Manual build with all 3 node types (4 min)
3. API trigger: sync, async, duplicate key, 429 (3 min)
4. Task complete, then run history (3 min)
5. AI clarify → preview → accept → publish (3 min)
6. Isolation and restart recovery (2 min)

---

## 15. Design decisions and trade-offs

| Decision | Chosen | Alternative considered | Why |
|---|---|---|---|
| Tenant isolation | Shared schema, `tenant_id` on every row, forced RLS, non-owner app role | Schema per tenant | One migration path. The DB enforces isolation and fails safe when scope is missing. Schema-per-tenant multiplies migrations and pool management. Cost: correctness depends on scope being set every transaction, which is why it lives in one dependency and is tested. |
| Execution persistence | Run state, current node and context in Postgres, committed after every node. Workers claim runs with `SKIP LOCKED` and a lease. | Message broker (RabbitMQ/Redis) plus workers | One source of truth and fewer moving parts. Committed progress survives a restart, and a lease token stops a stale worker overwriting newer results. A webhook whose response was lost can repeat (mitigated by `X-Idempotency-Key`). Cost: the DB carries queue load. Next step at scale is a broker with an outbox. |
| Task pause/resume | The run is saved as `paused` at the task node, with nothing in memory. Completing the task queues the successor in one transaction. | Keep a coroutine or thread waiting for the decision | Tasks take hours or days and must survive restarts and new versions. Pinning the run to its version keeps it on its original rules. |
| AI output validation | Pydantic discriminated union per node type, plus the same `validate_graph()` the manual builder uses. Proposals are never saved until accepted. | Trust any JSON that parses, or validate only on publish | Valid JSON can still be a broken graph (wrong tenant's user, missing branch, bad reference). One validator keeps manual and AI parity. |
| AI orchestration | One LangGraph state graph with deterministic routing, invoked per message; state persisted in `ai_sessions`. One model call per turn, at most one repair call. | Plain function calls; a multi-agent or tool-calling loop; LangGraph checkpointer | The graph makes the bounded flow (load → generate → validate → repair once → store) explicit and testable. Tool-calling loops are unbounded and harder to secure; a checkpointer would add a second store for state Postgres already holds. Cost: a framework dependency (and `langchain-core`) for a small graph. |
| AI providers | Groq first, Gemini configurable, both over REST with JSON-Schema output; an ordered fallback chain on rate limits and outages (added after live testing hit Groq's free-tier limit) | Provider SDKs; fail and ask the user to retry | httpx is already a dependency, so each provider is ~40 lines behind one interface. Fallback keeps a conversation going; every reply is validated the same way whichever model wrote it, so a weaker fallback can only cause a repair or a clarification, never an invalid proposal. Cost: replies may differ in style between models, and provider API changes are ours to track. |
| Tenant deletion record | The tenant's audit trail is deleted with its data; the deletion is recorded only in the runtime log as `tenant.deleted` with the tenant id and platform admin id. | Keep a platform-level audit table that survives tenant deletion | The brief requires deleting all of a tenant's data, including its audit log. Cost: the deletion record lives only as long as runtime logs are retained, and it is not queryable from the app. |
| Poll tokens | Derived: `base64url(HMAC-SHA256(POLL_TOKEN_SECRET, run_id))`, nothing stored. | Random token stored hashed on the run | A duplicate trigger (often a retry after a lost response) must return a working token, which a shown-once random token cannot. Cost: rotating the secret invalidates every outstanding token. |

## 16. Open questions (assumed answers until confirmed)

| Question | Assumed answer |
|---|---|
| Parallel branches, joins, loops? | One active path. The validator rejects fan-out (two edges from one handle) and cycles with a clear error. Converging branches (fan-in) are allowed. |
| Sync mode when the run reaches a task? | 202 with `paused` status and `status_url` |
| Signing secret: inbound, outbound or both? | Outbound only (`X-Webhook-Signature`). Inbound calls are authenticated by the hook token. One secret both ways would let receivers forge triggers. If inbound is required, add a **separate** inbound secret. |
| In-flight runs when a tenant is suspended? | Frozen (not claimed), resume on reactivation |
| Notification channel? | In-app only |
| Cross-tenant database access without `BYPASSRLS`? | **Decided (M1):** no role has `BYPASSRLS`. `wf_platform` gets permissive policies on `tenants` (`SELECT`, `INSERT`, `UPDATE`), `users` (`SELECT`, `INSERT`) and `audit_logs` (`INSERT` only), and no `DELETE` anywhere. `claim_next_run()` is a `SECURITY DEFINER` function owned by `wf_owner`, backed by policies `TO wf_owner` (`SELECT`/`UPDATE` on `workflow_runs`, `SELECT` on `tenants`); only `wf_worker` may execute it. Roles are created with plain SQL as `neondb_owner`, with no console roles and no ownership transfers. Tenant deletion is unchanged (`wf_app`, scoped, `WHERE id = :id`, exactly one row). |
| Poll token for a duplicate trigger? | **Decided (M4):** `base64url(HMAC-SHA256(POLL_TOKEN_SECRET, run_id))`, nothing stored, `poll_token_hash` dropped. A duplicate returns the same token. |
| Sync wait capacity? | **Decided (M4):** semaphore of `SYNC_MAX_CONCURRENT` (default 20) per API process; when full, 202 immediately. |

---

## 17. Rules for Claude Code

- Frontend and backend are separate projects. Never import across them. The frontend talks to the backend only through `/api/*` with generated types, and holds no business rules. Every check happens on the backend.
- Work in one project at a time, and run commands from that project's root.
- Never query tenant tables outside `tenant_session()`. Never take `tenant_id` from a request body or query string.
- Every write goes through `services/` so it is audited. Direct SQL writes to business entities call `audit()` explicitly.
- Set `session.info["tenant_id"]` and let the `after_begin` hook scope each transaction. Never call `set_config` ad hoc.
- Commit before returning 202 or starting a sync wait. Never hold a transaction open while waiting or calling external HTTP.
- `engine/` has no FastAPI imports and no LLM calls. Keep handlers pure where possible.
- Validate everything with Pydantic and return the shared error shape.
- Don't add anything listed as out of scope in §1. Don't add new infrastructure.
- Keep the UI plain and functional (Tailwind). Correct behaviour matters more than visuals.
- Don't log secrets. Show the signing secret once, then masked.
- Finish each milestone with its tests passing before starting the next.
