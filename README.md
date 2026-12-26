# Nodify

Design workflows. Orchestrate operations.

Nodify is a multi-tenant workflow orchestration platform. Organisations design internal processes, such as ticket routing, refunds, leave approval or onboarding, as visual workflows. Nodify runs them, combining automated steps with human decisions.

## Access Nodify

Nodify is live at <https://nodify-alpha.vercel.app>. Sign in to the Acme HR workspace with one of these accounts:

| Role | Email | Password |
|---|---|---|
| Administrator | `admin@acme.test` | `Workflow-demo-1` |
| Manager | `manager1@acme.test` | `Workflow-demo-1` |
| Manager | `manager2@acme.test` | `Workflow-demo-1` |

The administrator builds and runs workflows, uses AI Architect and manages users, task forms and the audit log. Managers see and complete the tasks assigned to them.

**Note:** Nodify is hosted on free-tier infrastructure. The application may take up to a minute to respond after a period of inactivity.

**Important:** This is a shared workspace. Please avoid entering personal, confidential, or sensitive information.

## How It Works

A workflow is a graph of steps connected by labelled branches:

| Step | What it does |
|---|---|
| **Condition** | Branches on data from the request or from earlier steps |
| **Webhook** | Calls an external HTTP API, with retries and an optional failure branch |
| **Task** | Pauses the run until the assigned person completes a form, approving or rejecting |

- **Triggering.** An external system starts a run with one HTTP POST to the workflow's trigger URL. Each run uses the version that was published when it started, and a retried request with the same idempotency key returns the existing run instead of creating a new one.
- **Run history.** Every step is recorded with its input, output and attempts, and condition steps show why they took their branch.
- **AI Architect.** Describe a workflow in plain English. AI Architect asks clarifying questions and proposes a graph that uses the organisation's real users and task forms. Proposals pass the same validator as hand-built workflows and are saved as drafts; a person always publishes them.
- **Tenant isolation.** Each organisation's data is separated by PostgreSQL row-level security, enforced by restricted database roles rather than application filters alone.

## System Architecture

```mermaid
%%{init: {"flowchart": {"htmlLabels": false, "nodeSpacing": 45, "rankSpacing": 60, "padding": 20}}}%%
flowchart TB
    User["Browser"] --> SPA["React app on Vercel"]
    SPA -->|"REST + JWT"| API
    Ext["External system"] -->|"trigger URL"| API

    subgraph Render["Render web service"]
        API["FastAPI API"] --> AI["AI Architect"]
        Worker["Worker"] --> Engine["Workflow engine"]
    end

    AI -->|"tenant users and forms"| LLM["LLM providers"]
    API -->|"tenant-scoped"| DB[("Neon PostgreSQL")]
    Worker -->|"claims runs"| DB
    Engine -->|"signed webhooks"| Target["External APIs"]
    AI ~~~ DB
    Engine ~~~ DB
```

- **API** authenticates requests, validates input and records each trigger as a queued run before replying.
- **Worker** claims queued runs with a lease, executes one step at a time and commits each result together with the next position, so a restart resumes where it stopped. On Render it runs inside the API process; locally it is a separate process.
- **PostgreSQL** is the only state store and also the run queue. Every tenant table has forced row-level security, and each transaction is scoped to one tenant.
- **AI Architect** sees only the current tenant's active users and task forms, never run data or other tenants.

## Technology Stack

| Area | Technology |
|---|---|
| Frontend | React 19, TypeScript, Vite, Tailwind CSS 4, TanStack Query, React Flow |
| Backend | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2, httpx |
| Database | PostgreSQL 16+ with row-level security, Alembic migrations |
| AI | LangGraph; Groq, Gemini and NVIDIA over REST with JSON-schema output and automatic failover |
| Testing | pytest, Ruff, ESLint, TypeScript build |
| Hosting | Vercel (frontend), Render (API and worker), Neon (PostgreSQL) |

## Repository Structure

| Path | Contents |
|---|---|
| `workflow-engine-backend/` | API, worker, workflow engine, AI Architect, migrations, seed script and tests |
| `workflow-engine-frontend/` | React single-page app |
| `docs/ARCHITECTURE.md` | Detailed design, data model, API contracts and design decisions |

## Running Locally

**Prerequisites:** [uv](https://docs.astral.sh/uv/) (installs Python 3.12), Node.js 22.12+, and a PostgreSQL 16+ database such as a free [Neon](https://neon.tech) project. An AI provider key is optional; without one, everything except AI Architect works.

**1. Backend setup** (`workflow-engine-backend/`):

```bash
uv sync
cp .env.example .env
```

Set three values in `.env`:

| Variable | Value |
|---|---|
| `DATABASE_URL` | PostgreSQL owner connection string. For Neon, use the direct host (not `-pooler`) with `sslmode=require` |
| `JWT_SECRET`, `POLL_TOKEN_SECRET` | Two different random strings of at least 32 characters: `uv run python -c "import secrets; print(secrets.token_urlsafe(48))"` |

To enable AI Architect, also add `GROQ_API_KEY`, `GEMINI_API_KEY` or `NVIDIA_API_KEY`. Everything else has a working default.

**2. Database and demo data:**

```bash
uv run python -m scripts.db_bootstrap apply   # creates the restricted roles and the app and test databases
uv run alembic upgrade head                   # creates the schema
uv run python -m scripts.seed                 # demo tenants, users, workflows and runs
```

The roles are derived from the owner in `DATABASE_URL`, and none of them can bypass row-level security. The seed creates two organisations with four published workflows that together cover every step type, and prints each workflow's trigger URL. Its webhook steps call the API's built-in `/mock` receiver, so no external service is contacted.

**3. Frontend setup** (`workflow-engine-frontend/`):

```bash
npm ci
cp .env.example .env   # VITE_API_BASE_URL=http://localhost:8000
```

**4. Start the three processes**, each in its own terminal:

```bash
uv run uvicorn app.main:create_app --factory --port 8000   # API (workflow-engine-backend/)
uv run python -m app.worker                                # worker (workflow-engine-backend/)
npm run dev                                                # frontend (workflow-engine-frontend/)
```

Open <http://localhost:5173>. API documentation is at <http://localhost:8000/docs>. Without the worker, triggered runs stay queued.

To trigger a workflow from the command line, use a URL printed by the seed:

```bash
uv run python -m scripts.trigger send <TRIGGER_URL> '{"ticket_id":"T-1","category":"fee","student_id":"S-1"}' --wait 10
```

## Tests

| Suite | Command | Result |
|---|---|---|
| Backend unit tests | `uv run python -m pytest tests/unit` | 270 passed |
| Backend integration tests | `uv run python -m pytest tests/integration` | 141 passed |
| Backend lint | `uv run ruff check . && uv run ruff format --check .` | Clean |
| Frontend lint and build | `npm run lint && npm run build` | Pass |

- **Unit tests** need no database. They include the execution-engine tests for condition evaluation (`test_conditions.py`), node traversal (`test_traversal.py`) and idempotency (`test_idempotency.py`).
- **Integration tests** run against the separate `workflow_engine_test` database with the restricted roles. They cover tenant isolation, concurrent duplicate triggers, double task submissions and worker crash recovery, and they refuse to run against a database whose name doesn't end in `_test`.
- **AI providers are faked** in all tests, so no test sends data to an external service.

Unit, lint and build results are from 26 December 2026; integration results are from 20 December 2026, on a local PostgreSQL 18.7 test database. Code coverage was not measured.

## Deployment

The live application runs on free tiers: the frontend on **Vercel**, the API on one **Render** web service, and the database on **Neon**. Render's free plan has no background workers, so `RUN_WORKER_IN_API=true` runs the worker as a thread inside the API process, with the same claiming and recovery rules.

To deploy your own instance, provision and migrate the database first, then:

1. **Render:** create a Blueprint from this repository. `render.yaml` defines the service; enter `DATABASE_URL`, `JWT_SECRET`, `POLL_TOKEN_SECRET`, `CORS_ORIGINS` and any AI keys when prompted.
2. **Vercel:** import the repository with `workflow-engine-frontend` as the root directory and set `VITE_API_BASE_URL` to the Render URL. `vercel.json` handles the build and page-refresh routing.
3. **CORS:** set `CORS_ORIGINS` on Render to the Vercel URL and redeploy.
4. **Demo webhooks:** seed with `--base-url https://<your-api>.onrender.com`, or update the seeded webhook steps in the builder, so they call the hosted `/mock` receiver instead of `localhost`.

**Free-tier limitations:**
- The API sleeps after 15 minutes without traffic, and the next request takes about a minute. Queued runs and retries continue when it wakes.
- Uploaded files are lost on every restart or redeploy, because the filesystem is temporary.

## Documentation

[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) covers the design in detail: the data model and row-level security, database roles, the execution engine and worker, the trigger API and idempotency, the task flow, AI Architect, and the main design decisions.
