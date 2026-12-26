# Nodify

This repository contains Nodify, a multi-tenant workflow orchestration platform built on a workflow engine. Organisations design workflows on a visual canvas or with AI assistance. An HTTP request starts a run against a published version. A run can evaluate conditions, call external APIs and pause for a human decision.

## Repository layout

| Path | Responsibility |
| --- | --- |
| `docs/ARCHITECTURE.md` | System design, data model, API contracts and implementation milestones |
| `workflow-engine-backend/app/api/` | FastAPI routes, authentication and request validation |
| `workflow-engine-backend/app/services/` | Business rules, transaction boundaries and audit records |
| `workflow-engine-backend/app/engine/` | Graph validation, template resolution, traversal and node handlers |
| `workflow-engine-backend/app/worker/` | Run claiming, execution and recovery |
| `workflow-engine-backend/app/ai/` | AI Architect: tenant-scoped context, prompt, LangGraph agent and LLM providers (Groq, Gemini) |
| `workflow-engine-frontend/` | React and TypeScript client, workflow canvas, task forms and run history |

## Scope and working rules

- Treat `docs/ARCHITECTURE.md` as the source of truth. If the code and specification disagree, stop, describe the conflict and ask for clarification before proceeding.
- Work on one milestone at a time in the order defined in §14. Start the next milestone only when explicitly requested.
- Follow the assumptions in §16 until a decision is confirmed. Document approved changes to API contracts, persistence or execution rules alongside the implementation.
- Keep Redis, Celery, message brokers, LangChain, MCP, RAG, vector stores, LangSmith, parallel branches, email notifications and application Dockerfiles out of scope. Ask before adding infrastructure or dependencies beyond §3.
- LangGraph is approved for M8 AI Architect conversation orchestration only (`app/ai/agent.py`). The execution engine, runner and worker never use it.
- Never import code across the frontend and backend projects. The frontend calls only `/api/*` endpoints using generated types.

Before planning a milestone, read the corresponding sections of `docs/ARCHITECTURE.md`.

| Milestone | Sections |
| --- | --- |
| M0 · Project setup | §2–3, §11 |
| M1 · Database and tenancy | §4–5 |
| M2 · Execution engine | §6–7, §10 (graph validation), §13 |
| M3 · Runner and worker | §7 |
| M4 · Trigger API | §8, §9.2 |
| M5 · Workflow and task APIs | §4 (audit logging), §7, §9.2 |
| M6 · Seed data | §6, §12 |
| M7 · Frontend | §9.1, §11 |
| M8 · AI assistant | §10 |
| M9 · Setup and packaging | §11, §13 |
| M10 · Architecture PDF and demo | §14 (demo), §15 (design decisions) |

## Code organisation

Apply separation of concerns, high cohesion, low coupling, SOLID, DRY, KISS and YAGNI pragmatically, in every layer: API, schemas, services, core, engine, worker, scripts, tests and the frontend.

- Every file owns a meaningful responsibility, named after the behaviour or domain it owns (`conditions.py`, `task_service.py`). Before creating a file, check whether an existing module already owns that responsibility.
- Group related code by business domain. Do not create a file per endpoint, schema, function, class, hook or component, and do not mirror every router with its own schema or service file.
- Split a module only when its parts change independently, depend on significantly different things, or separation clearly improves testability. There are no file-count or line-count targets. Inside a larger module, keep related parts together under short section comments.
- No placeholder modules, empty packages, generic wrappers, pass-through functions, unnecessary service classes, speculative abstractions or files kept "for later". Introduce a shared abstraction only when it removes real duplication or isolates a dependency.
- Do not force identical directory structures across layers. Keep independently useful modules, such as each node handler, separate.
- Use descriptive names, typed interfaces, explicit inputs and focused functions. Comments explain non-obvious decisions and constraints, never restate the code. Preserve the original cause when handling errors.
- List every new file and its purpose in the plan.

### Layer boundaries

- API routes handle HTTP input, authentication and response mapping. Services own business rules, authorisation and transaction boundaries. Each business rule has one implementation, reused by every entry point.
- Condition evaluation, template resolution and graph traversal take plain inputs. Database access lives in the runner and services; external HTTP calls live in the webhook handler.
- The worker claims and recovers runs and delegates node execution to the engine. Model calls stay in the AI authoring module.
- Keep database models (`app/models.py`) separate from API schemas. Avoid circular imports and duplicate model definitions.
- React components render and handle interaction. HTTP requests live in the API client and server state in query hooks. Group the frontend by feature, reuse existing components before adding abstractions, and rely on the backend's validation results for workflow rules.

### API and schema layout

`app/api/` holds `router.py` and `deps.py`, plus one module per area. The health endpoint is registered in `main.py`. A module may hold several `APIRouter` instances when prefixes, permissions or authentication dependencies differ.

| Module | Routes | Schemas in `app/schemas/` |
| --- | --- | --- |
| `auth.py` | Login and current principal | `auth.py` |
| `administration.py` | Tenant users, settings, audit logs | `administration.py` |
| `platform.py` | Platform administration, tenant lifecycle | `platform.py` |
| `workflows.py` | Workflows, versions, authenticated run history | `workflows.py` (including runs and execution history) |
| `tasks.py` | Tasks, task types, notifications, attachments | `tasks.py` |
| `hooks.py` | External triggers and status polling | `hooks.py` |
| `mock.py` | Development-only webhook receiver | none |
| `ai.py` | AI Architect sessions, messages, accept, discard | `ai.py` |

`app/schemas/common.py` holds health, error and genuinely shared structures. Group each area's request, response and validation models together.

### Refactoring safeguards

Preserve API contracts, operation IDs, authentication, permissions, tenant isolation, Pydantic validation and serialisation behaviour. Update imports and registrations consistently, compare the route list and OpenAPI document before and after a structural change, and keep the tests passing. Update `docs/ARCHITECTURE.md` §11 alongside approved structural changes; this section supersedes its earlier file-by-file examples.

## Tenant isolation and data access

- Derive tenant scope from verified credentials. For webhook requests, verify that the hook belongs to the tenant in the URL. Never accept a tenant override from the payload.
- Set tenant context on every database transaction, including worker steps and status polling. Use the scoped session helper and keep row-level security enabled.
- Keep platform administration and worker claims separate from ordinary tenant queries. Use tenant-aware foreign keys for relationships between tenant-owned records.
- No database role has `BYPASSRLS`. Cross-tenant access goes through role-targeted RLS policies only: `wf_platform` reads and writes the few tables its policies allow, and `wf_owner` backs the `claim_next_run()` function. Explicitly identify the target of every `wf_platform` statement, for example `WHERE id = :id`, and never use it for deletes.
- Delete a tenant under the RLS-bound `wf_app` role with the target tenant in scope and an explicit ID predicate. Roll back unless exactly one tenant row was deleted.
- Record business changes and the responsible actor in the same transaction. Redact credentials, tokens and sensitive headers from logs, audit records and run history.
- Apply schema changes through Alembic. Update `.env.example` when configuration changes and keep credentials out of version control.

## Workflow execution

- Pin each run to the published version selected when the trigger is accepted. Publishing or rolling back affects future runs only.
- Enforce idempotency in PostgreSQL by tenant, workflow and request key. A matching retry must reuse the existing run. Reject a reused key with a different payload.
- Commit a queued run before returning its ID or waiting for completion. Keep database transactions short and release them before external HTTP calls.
- Persist each node result, updated context and next execution position atomically. Check the worker's lease token before committing progress.
- Create the task, form snapshot and notification in the same transaction that pauses the run. A decision must close the task once and either queue the selected successor or finish the run.
- Follow labelled graph edges regardless of canvas position. Resolve templates through the supported data paths and operators. Never evaluate user input as executable code.

## Workflow authoring

- Use the same graph schema and validator for manual and AI-assisted workflows. Manual drafts may be incomplete. Only valid published versions can run.
- Limit AI context to the current tenant's permitted users, task types and authoring session. Ask for missing configuration before proposing a graph.
- Revalidate an AI proposal on acceptance. Acceptance saves a draft. Publishing requires a separate human action.
- Keep execution independent of FastAPI and the language model. Enforce permissions and business rules on the server.
- Never hold a database transaction open during a model call. The model receives only the current tenant's active users and task forms, the supported graph spec, the conversation and the previous proposal. Provider-specific code stays in `app/ai/providers.py`; tests fake only the provider call.
- Never log prompts, conversation text, model replies or API keys. AI log lines carry the session id, provider, outcome, generation count and duration.

## Runtime logging

A run should be traceable from trigger to completion across the API and worker. Write one structured line per meaningful event. Include enough context to explain the outcome and any next action.

- Include a UTC timestamp, level, component and stable event name. Use the same `tenant_id` and `run_id` across processes. Add `request_id`, `workflow_id`, `version_id`, `node_id` or `task_id` only when relevant and available.
- Log persisted state changes after commit. Keep each line concise and actionable: state the outcome, and include the selected branch, HTTP status, attempt, elapsed time, retry delay or a sanitised failure reason when it explains that outcome.
- Log each event once, in the component responsible for it. Omit routine polling, idle worker checks, health checks, routine SQL statements and function entry or exit messages.
- Never log raw payloads, task responses, prompts, credentials, connection strings, sensitive headers or URLs containing tokens. Use safe error codes and concise, sanitised reasons. Apply the same redaction to access logs and exception details.
- Keep runtime logs separate from the tenant audit trail. Log levels and noise filtering must never suppress required audit records.

| Level | When to use it |
| --- | --- |
| `INFO` | A trigger is accepted or deduplicated, a branch is selected, a run pauses or resumes, or a run succeeds. |
| `WARNING` | A webhook retry is scheduled, a failure branch is taken, or a worker recovers an expired claim. Include the recovery action. |
| `ERROR` | A run fails or an operation cannot continue. Identify the failing step, cause and final outcome. |
| `DEBUG` | Targeted diagnostics during troubleshooting. Disable by default. |

Example of a webhook retry followed by successful completion, using abbreviated IDs.

```text
2026-12-19T06:10:00Z WARNING worker webhook.retry_scheduled tenant_id=t1 run_id=r42 node_id=finance http_status=503 attempt=1 max_attempts=3 retry_in_ms=2000
2026-12-19T06:10:02Z INFO worker run.succeeded tenant_id=t1 run_id=r42 node_id=finance http_status=200 attempt=2 duration_ms=2180
```

## Verification

Run commands from the indicated project directory after following the setup instructions in the README.

| Directory | Command | Purpose |
| --- | --- | --- |
| `workflow-engine-backend/` | `python -m pytest tests/unit` | Check condition evaluation, traversal and idempotency decisions |
| `workflow-engine-backend/` | `python -m pytest tests/integration` | Check tenant isolation, concurrent triggers and task decisions against PostgreSQL |
| `workflow-engine-frontend/` | `npm run gen:api` | Regenerate client types from the running API after contract changes |
| `workflow-engine-frontend/` | `npm run lint` and `npm run build` | Check client code and verify the production build |

For isolation changes, test with two tenants using the restricted application role. Verify that an unfiltered query returns only the active tenant's rows and that missing tenant context exposes no rows.

For logging changes, trace one run through the API and worker. Check that retries are distinguishable, idle polling stays quiet and no sensitive values appear.

For execution changes, verify that a paused run resumes on its original version after a worker restart and that a repeated task decision cannot advance it twice.

Before completing a milestone, review the changed files. Confirm that each file has a clear purpose, dependency boundaries are intact and tests exercise the same business rules used in production.

Report the checks performed, their results and any behaviour that remains unverified.
