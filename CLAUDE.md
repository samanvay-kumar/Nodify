# Workflow Engine

This repository contains a multi-tenant workflow engine. Organisations design workflows on a visual canvas or with AI assistance. An HTTP request starts a run against a published version. A run can evaluate conditions, call external APIs and pause for a human decision.

## Repository layout

| Path | Responsibility |
| --- | --- |
| `docs/ARCHITECTURE.md` | System design, data model, API contracts and implementation milestones |
| `workflow-engine-backend/app/api/` | FastAPI routes, authentication and request validation |
| `workflow-engine-backend/app/services/` | Business rules, transaction boundaries and audit records |
| `workflow-engine-backend/app/engine/` | Graph validation, template resolution, traversal and node handlers |
| `workflow-engine-backend/app/worker/` | Run claiming, execution and recovery |
| `workflow-engine-backend/app/ai/` | Tenant-scoped context and workflow proposals |
| `workflow-engine-frontend/` | React and TypeScript client, workflow canvas, task forms and run history |

## Scope and working rules

- Treat `docs/ARCHITECTURE.md` as the source of truth. If the code and specification disagree, stop, describe the conflict and ask for clarification before proceeding.
- Work on one milestone at a time in the order defined in §14. Start the next milestone only when explicitly requested.
- Follow the assumptions in §16 until a decision is confirmed. Document approved changes to API contracts, persistence or execution rules alongside the implementation.
- Keep Redis, Celery, message brokers, LangChain, LangGraph, MCP, RAG, parallel branches, email notifications and application Dockerfiles out of scope. Ask before adding infrastructure or dependencies beyond §3.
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

## Separation of concerns and clean code

Give each file one clear responsibility. Name it after the behaviour it owns, such as `conditions.py` or `task_service.py`. Keep related functions together. Split a file when its parts change for different reasons, regardless of line count.

- Keep API routes focused on HTTP input, authentication and response mapping. Delegate business decisions, authorisation and transaction coordination to services.
- Keep condition evaluation, template resolution and graph traversal testable with plain inputs. Isolate database access in the runner and services, and external HTTP calls in the webhook handler.
- Let the worker claim and recover runs. Delegate node execution to the engine. Keep model calls in the AI authoring module.
- Keep React components focused on rendering and user interaction. Put HTTP requests in the API client and server state in query hooks. Use the backend's validation results for workflow rules.
- Give each business rule one implementation. Reuse it across entry points. Introduce a shared abstraction only when it removes duplication or isolates a dependency.
- Use descriptive names, explicit inputs and typed return values. Keep functions focused on one operation. Explain non-obvious decisions in comments and preserve the original cause when handling errors.

For example, when a reviewer completes a task, the route parses the request, the task service verifies the assignee, and the engine selects the next edge. The service commits the task decision and run update together.

## Tenant isolation and data access

- Derive tenant scope from verified credentials. For webhook requests, verify that the hook belongs to the tenant in the URL. Never accept a tenant override from the payload.
- Set tenant context on every database transaction, including worker steps and status polling. Use the scoped session helper and keep row-level security enabled.
- Keep platform administration and worker claims separate from ordinary tenant queries. Use tenant-aware foreign keys for relationships between tenant-owned records.
- The `wf_platform` role bypasses row-level security (RLS). Explicitly identify the target of every statement it runs, for example `WHERE id = :id`. Never use it for deletes.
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

## Runtime logging

A run should be traceable from trigger to completion across the API and worker. Write one structured line per meaningful event. Include enough context to explain the outcome and any next action.

- Include a UTC timestamp, level, component and stable event name. Use the same `tenant_id` and `run_id` across processes. Add `request_id`, `workflow_id`, `version_id`, `node_id` or `task_id` only when relevant and available.
- Log persisted state changes after commit. Include the selected branch, HTTP status, elapsed time or retry delay when it explains the outcome.
- Log each event once, in the component responsible for it. Omit routine polling, idle worker checks, health checks, routine SQL statements and function entry or exit messages.
- Never log raw payloads, task responses, prompts, credentials, headers or URLs containing tokens. Use safe error codes and concise, sanitised reasons. Apply the same redaction to access logs and exception details.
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
