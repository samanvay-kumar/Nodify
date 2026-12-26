# Nodify

Design workflows. Orchestrate operations.

## Project Overview

Nodify is a multi-tenant workflow orchestration platform. An organisation (tenant) designs internal workflows, such as support ticket routing, refunds, leave approval or onboarding, and Nodify runs them, mixing automated steps with human decisions.

A workflow is a graph with three kinds of steps:

- **Condition**: branches on data from the request or from earlier steps.
- **Webhook**: calls an external HTTP API, with retries and an optional failure branch.
- **Task**: pauses the run until an assigned person completes a form, approving or rejecting.

An external system starts a run with one HTTP POST to the workflow's trigger URL. Each run is pinned to the published version it started on. Retried requests with the same idempotency key reuse the existing run. Run history shows every step, its input and output, and why a condition went the way it did.

Workflows can be built by hand on a visual canvas, or described in plain English to **AI Architect**. AI Architect asks clarifying questions and proposes a graph that uses the organisation's real users and task forms. Every proposal goes through the same validator as manual workflows. It is saved only as a draft, and a person has to publish it.

Each tenant's data is isolated with PostgreSQL row-level security, enforced by restricted database roles rather than application filters alone.

## Technology Stack

| Area | Technology |
|---|---|
| Frontend | React 19, TypeScript 5.9, Vite 8, Tailwind CSS 4, TanStack Query 5, React Flow (`@xyflow/react` 12) |
| Backend API | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2, httpx |
| Database | PostgreSQL 16 or newer with row-level security; Alembic migrations. Developed on Neon |
| Workflow engine | In-house: graph validation, template resolution, condition evaluation and traversal in `app/engine/`, executed by a separate worker process that claims queued runs from PostgreSQL |
| AI | LangGraph for the AI Architect conversation; Groq, Gemini and NVIDIA called over their REST APIs with JSON-schema output and automatic failover |
| Testing | pytest (unit and PostgreSQL integration tests), Ruff, ESLint, TypeScript build |
| Tooling | uv for Python, npm for Node |

## Prerequisites

| Software | Version |
|---|---|
| [uv](https://docs.astral.sh/uv/) | Any recent version. It installs Python 3.12, which the project requires (`>=3.12,<3.13`) |
| Node.js and npm | Node 22.12 or newer |
| PostgreSQL | 16 or newer: a [Neon](https://neon.tech) project, or your own server (see step 3) |
| AI provider key | Optional: Groq, Gemini or NVIDIA. Without one, everything except AI Architect works |

## Local Setup

The repository has two independent projects, which share no code:

| Path | Contents |
|---|---|
| `workflow-engine-backend/` | FastAPI API, worker, workflow engine, migrations, seed script, tests |
| `workflow-engine-frontend/` | React single-page app |
| `docs/ARCHITECTURE.md` | Design, data model and API contract |

### 1. Get the code

Extract the submitted ZIP (or clone the repository) and open a terminal in its root folder.

### 2. Install backend dependencies

```bash
cd workflow-engine-backend
uv python install 3.12
uv sync
cp .env.example .env
```

### 3. Configure the backend

Edit `workflow-engine-backend/.env`. Three values are **required**:

| Variable | Value |
|---|---|
| `DATABASE_URL` | The PostgreSQL owner connection string. For Neon, copy the owner URI from the dashboard, use the direct host (not `-pooler`) and keep `sslmode=require` |
| `JWT_SECRET` | At least 32 random characters |
| `POLL_TOKEN_SECRET` | At least 32 random characters, different from `JWT_SECRET` |

Generate each secret with:

```bash
uv run python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Everything else in `.env.example` has a working default.

**Using your own PostgreSQL instead of Neon:**
- The server must accept TLS connections, because `sslmode=require` is enforced.
- The owner role in `DATABASE_URL` needs `CREATEROLE` and `CREATEDB`.
- `db_bootstrap check` reports Neon-specific findings, such as the owner not being named `neondb_owner`. These don't block `apply`.

I ran the test suite below against a local PostgreSQL 18 set up this way.

### 4. Provision database roles and run migrations

```bash
uv run python -m scripts.db_bootstrap check    # reports what the owner can do; changes nothing
uv run python -m scripts.db_bootstrap apply    # creates the roles and the two databases
uv run alembic upgrade head                    # creates the schema in workflow_engine
```

`apply` creates:
- **Four login roles**, each with a different job:
  - `wf_owner`: migrations and run claiming.
  - `wf_app`: API tenant requests, bound by row-level security.
  - `wf_worker`: the worker.
  - `wf_platform`: platform administration and login.
- **Two databases:**
  - `workflow_engine` for the app.
  - `workflow_engine_test` for integration tests.

No role has `BYPASSRLS`. The role passwords are derived from the owner password, so only `DATABASE_URL` needs configuring. `apply` is safe to re-run.

### 5. Configure AI Architect (optional)

Add at least one key to `.env`. Without a key, the AI Architect page shows a notice and every other feature works.

```bash
AI_PROVIDER=groq                       # preferred provider: groq, gemini or nvidia
AI_PROVIDER_ORDER=groq,gemini,nvidia   # failover order after it
GROQ_API_KEY=...
GEMINI_API_KEY=...
NVIDIA_API_KEY=...
```

Defaults:
- **Models:** Groq uses `openai/gpt-oss-120b`, Gemini `gemini-3.8-flash` with `gemini-3.5-flash-lite` as backup, and NVIDIA `nvidia/nemotron-3.5-super-vl-120b-a12b`.
- **Failover:** if a provider is rate-limited, slow or down, the request moves to the next provider that has a key. The failed provider is skipped until its cooldown ends.

Keys stay on the server and are never sent to the browser.

### 6. Install frontend dependencies

```bash
cd ../workflow-engine-frontend
npm ci
cp .env.example .env    # VITE_API_BASE_URL=http://localhost:8000
```

## Seed Data

From `workflow-engine-backend/`:

```bash
uv run python -m scripts.seed
```

The seed uses the same services as the API, so everything it creates is validated and audited like real use. It prints each workflow's trigger URL.

| Tenant | Users | Task forms | Published workflows |
|---|---|---|---|
| Greenfield College Support | Grace Admin (`admin@greenfield.test`, admin), `reviewer1@greenfield.test`, `reviewer2@greenfield.test` (members) | Fee dispute review, Manual refund review | **Ticket routing**: condition on category, a fee review task, webhooks. **Refund request**: webhook with retries and a failure branch to a manual review task |
| Acme HR | Ada Admin (`admin@acme.test`, admin), `manager1@acme.test`, `manager2@acme.test` (members) | Leave approval, IT checklist | **Leave approval**: condition, a manager approval task and webhooks. **Onboarding**: webhooks around an IT checklist task with file and user fields |

Together the four workflows cover all three node types, the API trigger and the task flow. The seed also starts a few demo runs, completes two tasks and leaves others open, so run history and task inboxes have data straight away.

**Demo logins** (password `Workflow-demo-1` for every account):

| Role | Account | Lands on |
|---|---|---|
| Platform admin | `platform@demo.test` | Tenants (create and manage organisations) |
| Tenant admin | `admin@greenfield.test`, `admin@acme.test` | Workflows, builder, AI Architect, users, task forms, audit log |
| Member (reviewer) | `reviewer1@greenfield.test`, `manager1@acme.test` | Tasks assigned to them |

Options:
- **`--password <value>`** sets a different password for all accounts.
- **`--base-url <url>`** is needed if the API won't run on `http://localhost:8000`. Seeded webhook steps call the API's built-in `/mock` receiver, so no external service is contacted.

**Running it again** deletes and recreates only the two demo tenants, with new IDs and trigger URLs. Other tenants and the platform admin account are left alone.

## Running the Application

Use three terminals.

**1. API** (`workflow-engine-backend/`):

```bash
uv run uvicorn app.main:create_app --factory --port 8000
```

**2. Worker** (`workflow-engine-backend/`):

```bash
uv run python -m app.worker
```

The API only accepts triggers and records them as queued runs. The worker claims queued runs from PostgreSQL and executes them step by step. Because they're separate, slow webhook calls and retries never block API requests. A run that a crashed worker left behind is picked up again when its lease expires. Without the worker, triggered runs stay queued.

**3. Frontend** (`workflow-engine-frontend/`):

```bash
npm run dev
```

| What | URL |
|---|---|
| Application | <http://localhost:5173> |
| API documentation (Swagger UI) | <http://localhost:8000/docs> |
| OpenAPI spec | <http://localhost:8000/openapi.json> |
| Health check | <http://localhost:8000/api/health> returns `{"status":"ok"}` |

**Triggering a workflow from the command line**, using a URL printed by the seed:

```bash
uv run python -m scripts.trigger send <TRIGGER_URL> '{"ticket_id":"T-1","category":"fee","student_id":"S-1"}' --wait 10
```

`--mode sync` waits for the result in the same request. `scripts.trigger duplicate` sends the same idempotency key twice to show that only one run is created. Workflows can also be run from the UI with **Run workflow**.

## Running Tests

All commands run from `workflow-engine-backend/` unless noted.

| Suite | Command | Needs |
|---|---|---|
| Backend unit tests | `uv run python -m pytest tests/unit` | Nothing: no database, no `.env` |
| Backend integration tests | `uv run python -m pytest tests/integration` | `DATABASE_URL` in `.env` and `db_bootstrap apply` done |
| Backend lint | `uv run ruff check .` and `uv run ruff format --check .` | |
| Frontend lint | `npm run lint` (in `workflow-engine-frontend/`) | |
| Frontend type check and build | `npm run build` (in `workflow-engine-frontend/`) | |

**About the test database:** integration tests never touch `workflow_engine`. They use `workflow_engine_test`, created by `db_bootstrap apply`, with the same restricted roles as the app. Before each test, they migrate it down and up and empty its tables. If any role URL points at a database whose name doesn't end in `_test`, they refuse to start.

The integration tests cover:
- tenant isolation between two tenants under the restricted role;
- concurrent triggers with the same idempotency key;
- task decisions that can't advance a run twice;
- worker lease recovery;
- the AI Architect API, with only the model call faked.

Unit tests fake the AI provider too, so no test sends data to an external service.

## Test Results

Actual output from the final run, 20 December 2026, on Linux with Python 3.12 and Node 26. Integration tests ran against a local PostgreSQL 18.7 test database (`workflow_engine_test`), not the Neon development database.

**Backend unit tests:**

```text
$ uv run python -m pytest tests/unit -q
........................................................................ [ 27%]
........................................................................ [ 54%]
........................................................................ [ 82%]
...............................................                          [100%]
263 passed in 1.02s
```

The execution-engine tests the assignment asks for are part of this suite:

```text
$ uv run python -m pytest tests/unit/test_conditions.py tests/unit/test_traversal.py tests/unit/test_idempotency.py -q
52 passed in 0.03s
```

| File | Tests | Covers |
|---|---|---|
| `test_conditions.py` | 31 | Condition evaluation: every operator, numeric and text comparison, nested AND/OR groups, empty and missing values, templates on both sides |
| `test_traversal.py` | 15 | Node traversal: following labelled edges (not canvas positions), condition and task branches, rejection ending a path, webhook retries and failure branches |
| `test_idempotency.py` | 6 | Idempotency key deduplication: same key and payload reuses the run, different payload is rejected |

**Backend integration tests:**

```text
$ uv run python -m pytest tests/integration -q
........................................................................ [ 51%]
.....................................................................    [100%]
141 passed in 19.29s
```

**Lint and build:**

```text
$ uv run ruff check . && uv run ruff format --check .
All checks passed!
107 files already formatted

$ npm run lint
> eslint . --max-warnings 0

$ npm run build
(!) Some chunks are larger than 500 kB after minification. ...
✓ built in 347ms
```

| Check | Result |
|---|---|
| Backend unit tests | 263 passed |
| Backend integration tests | 141 passed |
| Ruff | Clean |
| ESLint | No errors or warnings |
| Frontend build | Succeeds; Vite warns that one chunk is over 500 kB. The workflow builder is already loaded on demand |

I didn't measure code coverage, so no coverage percentage is reported.

## Deployment

The hosted demo runs on free tiers: the frontend on **Vercel**, the API on one **Render** web service with the worker embedded in it, and the existing **Neon** database.

### Local and hosted worker

| | Local | Render |
| --- | --- | --- |
| `RUN_WORKER_IN_API` | `false` (default) | `true` |
| Worker | Its own process: `uv run python -m app.worker` | A background thread inside the API, started and stopped by the app's lifespan |

Render's free plan has no background workers, so the API runs the worker loop itself. It uses its own `wf_worker` connection pool and the same claim, lease and recovery rules. Run exactly one API process (`--workers 1`); only one embedded worker starts per process.

### Deployment order

1. **Render (API).** In the Render Dashboard choose **New → Blueprint** and select this repository. `render.yaml` defines the service:

   | Setting | Value |
   | --- | --- |
   | Root directory | `workflow-engine-backend` |
   | Build command | `uv sync --frozen` |
   | Start command | `uv run uvicorn app.main:create_app --factory --host 0.0.0.0 --port $PORT --workers 1` |
   | Health check | `/api/health` |
   | Python | `PYTHON_VERSION=3.12.16` |

   Enter the prompted secrets: `DATABASE_URL`, `JWT_SECRET`, `POLL_TOKEN_SECRET`, `CORS_ORIGINS` and the AI keys. Use a temporary `CORS_ORIGINS` such as `http://localhost:5173` until the Vercel URL exists. When sharing the local database, reuse the local `POLL_TOKEN_SECRET` so poll tokens issued locally stay valid.
2. **Vercel (frontend).** Import the repository, set the root directory to `workflow-engine-frontend` and add `VITE_API_BASE_URL=https://<your-api>.onrender.com`. `vercel.json` sets `npm ci`, `npm run build`, the `dist` output and the rewrite that lets React Router handle page refreshes. The build fails if `VITE_API_BASE_URL` is missing or points at localhost, because the value is fixed into the bundle at build time.
3. **Back to Render.** Set `CORS_ORIGINS` to the Vercel URL, for example `https://nodify.vercel.app`, and redeploy.
4. **Seeded webhook URLs.** The seed points webhook steps at `http://localhost:8000/mock/...`. Without a change, hosted runs of the seeded workflows retry and then fail. In the builder, change `http://localhost:8000` to the Render URL in the webhook steps of Ticket routing, Refund request, Leave approval and Onboarding, then publish. Running the seed again with `--base-url` also works, but it deletes and recreates the demo tenants and their data.

The schema already exists in the shared database, so no migration or seed runs on deploy. Apply a future migration from your own machine with `uv run alembic upgrade head`.

### Environment variables

| Platform | Required | Optional |
| --- | --- | --- |
| Render | `DATABASE_URL`, `JWT_SECRET`, `POLL_TOKEN_SECRET`, `CORS_ORIGINS`, `RUN_WORKER_IN_API=true`, `PYTHON_VERSION` | `GROQ_API_KEY`, `GEMINI_API_KEY`, `NVIDIA_API_KEY`, `AI_PROVIDER`, `AI_PROVIDER_ORDER`, `LOG_LEVEL`, `AI_TIMEOUT_SECONDS` and the other optional settings in `workflow-engine-backend/.env.example` |
| Vercel | `VITE_API_BASE_URL` | |

### Free-tier limitations

- **Sleep.** Render stops a free web service after 15 minutes without traffic, and the next request takes about a minute to start it. While it sleeps, the embedded worker sleeps too: queued runs and scheduled webhook retries continue on the next visit, and nothing is lost.
- **Uploaded files.** The filesystem is temporary and the free plan has no persistent disk. Files uploaded to task forms are removed on every redeploy or restart. Their records remain and download as 404 *File not found*. Files uploaded locally are not on Render either.
- **Limits.** 512 MB of memory, 0.1 CPU and 750 free instance hours per workspace each month.
- **Shared database.** Local and hosted instances see the same data. Stop the local worker while testing the hosted site, otherwise it may claim hosted runs and call `localhost`.

### Post-deployment checks

1. `https://<api>/api/health` returns `{"status":"ok"}`, and the Render log shows `worker.started mode=embedded`.
2. The Vercel site loads, sign-in with a seed account works, and refreshing a page such as `/workflows` does not return 404.
3. **Run workflow** on a seeded workflow (after updating its webhook URLs) reaches *Succeeded* or *Paused*, and its steps appear in run history.
4. Triggering a run with `scripts.trigger` against the Render trigger URL returns a run whose status changes from `queued` to a final state.

## Architecture Documentation

[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) explains the design in detail: data model and row-level security, database roles, execution engine and worker, trigger API and idempotency, task flow, AI Architect, and the main design decisions. The backend and frontend folders each have a README with configuration tables and project-specific notes.
