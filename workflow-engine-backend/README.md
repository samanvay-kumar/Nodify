# workflow-engine-backend

FastAPI REST API, worker and execution engine for Nodify, the multi-tenant workflow orchestration platform.
Design and API contract: [`../docs/ARCHITECTURE.md`](../docs/ARCHITECTURE.md).

## Prerequisites

- [uv](https://docs.astral.sh/uv/) (installs Python 3.12 for you)
- A [Neon](https://neon.tech) Postgres project

## Setup

Run every command from this directory.

```bash
uv python install 3.12
uv sync
cp .env.example .env
```

In `.env`, set `DATABASE_URL` to the Neon owner connection string exactly as the dashboard
shows it, and `JWT_SECRET` and `POLL_TOKEN_SECRET` each to at least 32 random characters
(`python -c "import secrets; print(secrets.token_urlsafe(48))"`).

Then create the database roles and databases:

```bash
uv run python -m scripts.db_bootstrap check    # reports what the owner can do; changes nothing
uv run python -m scripts.db_bootstrap apply    # creates roles wf_owner, wf_app, wf_worker, wf_platform
                                               # and databases workflow_engine, workflow_engine_test
uv run alembic upgrade head                    # creates the schema in workflow_engine as wf_owner
```

`apply` is safe to re-run. Run `alembic upgrade head` again whenever a migration is added.

## Run

```bash
uv run uvicorn app.main:create_app --factory --port 8000
```

`curl http://localhost:8000/api/health` returns `{"status":"ok"}`. OpenAPI spec:
<http://localhost:8000/openapi.json>, interactive docs: <http://localhost:8000/docs>.
Stop with `Ctrl+C`.

Start the worker in a second terminal; it executes queued runs:

```bash
uv run python -m app.worker
```

## Demo data

```bash
uv run python -m scripts.seed      # replaces the two demo tenants; prints their trigger URLs
```

The seed creates a platform admin (`platform@demo.test`), Greenfield College Support
(`admin@`, `reviewer1@`, `reviewer2@greenfield.test`) and Acme HR (`admin@`, `manager1@`,
`manager2@acme.test`), all with the password `Workflow-demo-1` (change it with `--password`).
Webhook nodes call the API's `/mock` receiver, so pass `--base-url` if the API is not on
`http://localhost:8000`. It deletes and recreates only those two tenants.

`scripts/trigger.py` calls a trigger URL printed by the seed:

```bash
uv run python -m scripts.trigger send URL '{"ticket_id":"T-1","category":"fee","student_id":"S-1"}' --wait 10
uv run python -m scripts.trigger send URL '{"ticket_id":"T-2","category":"programme"}' --mode sync
uv run python -m scripts.trigger duplicate URL '{"ticket_id":"T-3","category":"programme"}'
uv run python -m scripts.trigger send REFUND_URL '{"student_id":"S-4","amount":80,"fail_first":2}' --wait 30
uv run python -m scripts.trigger burst URL '{"ticket_id":"T-5","category":"programme"}' --count 70
```

`fail_first=N` makes the first N refund calls return 503: 2 recovers on the third attempt,
3 or more takes the failure branch to a manual review task.

## Database connections

Only `DATABASE_URL` is configured. Every other connection is derived from it:

| Connection | User | Database |
|---|---|---|
| Bootstrap (`scripts/db_bootstrap.py`) | `neondb_owner` | as in `DATABASE_URL` |
| Migrations | `wf_owner` | `workflow_engine` |
| API tenant routes | `wf_app` | `workflow_engine` |
| Worker | `wf_worker` | `workflow_engine` |
| Platform routes, login | `wf_platform` | `workflow_engine` |
| Integration tests | same roles | `workflow_engine_test` |

- Each role's password is an HMAC-SHA256 of the owner password and the role name, so it never
  needs to be stored. After rotating the owner password in Neon, update `DATABASE_URL` and
  re-run `scripts.db_bootstrap apply`.
- A `-pooler` host is replaced by the direct host, because migrations and the bootstrap need
  a session-level connection.
- To use a specific URL for one role, set its override (see `.env.example`).

## Checks

```bash
uv run python -m pytest tests/unit          # no database or .env needed
uv run python -m pytest tests/integration   # needs DATABASE_URL; resets workflow_engine_test
uv run ruff check .
uv run ruff format --check .
```

The integration tests migrate `workflow_engine_test` down and up again and empty its tables
before each test. They refuse to run if any role URL points at a database not ending in `_test`.

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | required | Neon owner URI; all role URLs are derived from it |
| `JWT_SECRET` | required | Signs access tokens; at least 32 characters |
| `JWT_EXPIRE_MINUTES` | `480` | Access-token lifetime |
| `POLL_TOKEN_SECRET` | required | Derives each run's external poll token; at least 32 characters. Rotating it invalidates outstanding tokens |
| `SYNC_WAIT_SECONDS` | `30` | How long a `mode=sync` trigger waits for the run to finish |
| `SYNC_MAX_CONCURRENT` | `20` | Concurrent sync waits per API process; beyond it, sync triggers return 202 at once |
| `CORS_ORIGINS` | `http://localhost:5173` | Comma-separated allowed browser origins |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING` or `ERROR` |
| `UPLOAD_DIR` | `uploads` | Where uploaded files are stored, one folder per tenant |
| `AI_PROVIDER` | `groq` | AI Architect's preferred provider: `groq`, `gemini` or `nvidia`. Only that provider's key is needed |
| `AI_PROVIDER_ORDER` | `groq,gemini,nvidia` | Failover priority after `AI_PROVIDER`. Providers left out, or without a key, are skipped |
| `GROQ_API_KEY` | unset | Groq key. Without the selected provider's key AI Architect is off and everything else works |
| `GROQ_MODEL` | `openai/gpt-oss-120b` | Groq model with JSON-Schema output |
| `GEMINI_API_KEY` | unset | Gemini key, used when `AI_PROVIDER=gemini` |
| `GEMINI_MODEL` | `gemini-3.8-flash` | Gemini Flash model with JSON-Schema output |
| `GROQ_FALLBACK_MODEL` | empty | Optional second Groq model tried before the next provider (Groq limits each model separately). Empty goes straight to the next provider |
| `NVIDIA_API_KEY` | unset | NVIDIA API key (build.nvidia.com), used when `AI_PROVIDER=nvidia` or as a fallback |
| `NVIDIA_MODEL` | `nvidia/nemotron-3.5-super-vl-120b-a12b` | Model on NVIDIA's hosted API |
| `NVIDIA_FALLBACK_MODEL` | empty | Optional second NVIDIA model; shares the account's request limit |
| `NVIDIA_REASONING_EFFORT` | `low` | `none`, `low` or `high` (the API's own default is `high`, which is slower) |
| `NVIDIA_REQUESTS_PER_MINUTE` | `40` | The account limit, enforced per API process; calls over it fail over to the next model |
| `GEMINI_FALLBACK_MODEL` | `gemini-3.5-flash-lite` | Gemini equivalent. If both providers have keys, the other provider's models follow the selected provider's |
| `GROQ_BASE_URL` | `https://api.groq.com/openai/v1` | Groq API root (OpenAI-compatible); change only for a proxy or gateway. Blank uses the default |
| `NVIDIA_BASE_URL` | `https://integrate.api.nvidia.com/v1` | NVIDIA API root (OpenAI-compatible) |
| `GEMINI_BASE_URL` | `https://generativelanguage.googleapis.com/v1beta` | Gemini API root; change only for a proxy or regional endpoint. Blank uses the default |
| `AI_TIMEOUT_SECONDS` | `45` | Per model call; a turn makes at most two calls |
| `AI_MAX_OUTPUT_TOKENS` | `8192` | Output budget per model call (1024–65536). Reasoning models think inside it; a reply that reaches it is reported as cut off |
| `GROQ_STRICT_OUTPUT` | `false` | Groq strict structured output. Off by default: with gpt-oss-20b it was rejected more often than best-effort mode. Replies are validated by the backend either way |
| `DATABASE_URL_OWNER`, `_APP`, `_WORKER`, `_PLATFORM` | derived | Optional per-role overrides for `workflow_engine` |
| `TEST_DATABASE_URL_OWNER`, `_APP`, `_WORKER`, `_PLATFORM` | derived | Optional per-role overrides for `workflow_engine_test` |

## Logs

One line per event on stdout: `<UTC time> <LEVEL> <component> <event> key=value ...`.
Successful health checks are not logged. Unhandled errors log the error type and location,
never request data, and connection URLs are never logged.
