# workflow-engine-backend

FastAPI REST API, worker and execution engine for the multi-tenant workflow engine.
Design and API contract: [`../docs/ARCHITECTURE.md`](../docs/ARCHITECTURE.md).

> Status: M0 scaffold. The API serves `GET /api/health`; database schema, worker and
> business endpoints arrive in later milestones.

## Prerequisites

- [uv](https://docs.astral.sh/uv/) (installs Python 3.12 for you)
- A PostgreSQL 16 database: a [Neon](https://neon.tech) project (default), or Docker with
  Compose v2 for a local one

## Setup

Run every command from this directory.

```bash
uv python install 3.12
uv sync                      # creates .venv from uv.lock, including dev tools
cp .env.example .env         # then fill in the database URLs; never commit .env
```

## Run

```bash
uv run uvicorn app.main:create_app --factory --port 8000
```

- Health check: `curl http://localhost:8000/api/health` returns `{"status":"ok"}`.
- OpenAPI spec: <http://localhost:8000/openapi.json>, interactive docs at <http://localhost:8000/docs>.
- Add `--reload` to uvicorn while developing.

Stop the API with `Ctrl+C`.

## Database

The default is a Neon project. Put one connection URL per role in `.env`
(`DATABASE_URL_*` for `workflow_engine`, `TEST_DATABASE_URL_*` for `workflow_engine_test`),
using the direct endpoint and `?sslmode=require`. The code starts using them in M1, which
also sets up the roles on Neon.

The roles and databases are:

| Item | Purpose |
|---|---|
| `wf_owner` | Owns the schema; used by migrations |
| `wf_app` | API tenant routes, subject to RLS |
| `wf_worker` | Worker process, subject to RLS |
| `wf_platform` | Platform routes and login lookup; `BYPASSRLS` |
| `workflow_engine` | Development database |
| `workflow_engine_test` | Integration-test database |

### Optional: local PostgreSQL in Docker

Set `POSTGRES_PASSWORD` and the four `WF_*_PASSWORD` values in `.env`, then:

```bash
docker compose up -d db      # PostgreSQL 16 on 127.0.0.1:5433
docker compose stop db       # stop; data is kept
```

On first start, `db/init/01_roles.sql` creates the roles and both databases, with passwords
from `.env`. They are applied only when the `pgdata` volume is first created; to change them
later, alter the roles in Postgres or recreate the volume (`docker compose down -v`, which
**deletes all local data**). Connect with pgAdmin or psql at `localhost:5433`.

## Checks

```bash
uv run python -m pytest tests/unit    # unit tests; no database or .env needed
uv run ruff check .                   # lint
uv run ruff format --check .          # formatting
```

## Configuration

| Variable | Default | Used by |
|---|---|---|
| `DATABASE_URL_OWNER`, `_APP`, `_WORKER`, `_PLATFORM` | none | One URL per role for `workflow_engine` (read from M1) |
| `TEST_DATABASE_URL_OWNER`, `_APP`, `_WORKER`, `_PLATFORM` | none | Same roles for `workflow_engine_test` (read from M1) |
| `POSTGRES_PASSWORD` | none | Local Docker only: Postgres superuser |
| `WF_OWNER_PASSWORD`, `WF_APP_PASSWORD`, `WF_WORKER_PASSWORD`, `WF_PLATFORM_PASSWORD` | none | Local Docker only: role passwords for `01_roles.sql` |
| `CORS_ORIGINS` | `http://localhost:5173` | API: comma-separated allowed origins |
| `LOG_LEVEL` | `INFO` | API: `DEBUG`, `INFO`, `WARNING` or `ERROR` |

## Logs

The API writes one line per event to stdout:
`<UTC time> <LEVEL> <component> <event> key=value ...`.
Successful health checks are not logged, and unhandled errors log only the error type
and location, never request data.
