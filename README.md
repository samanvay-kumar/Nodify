# Workflow Engine

A multi-tenant workflow engine. Organisations design workflows on a visual canvas or with
AI assistance; an HTTP call starts a run that can branch on data, call external APIs and
pause for a person to decide. Each tenant's data is isolated by PostgreSQL row-level security.

> Status: M0 scaffold. Both projects start and the frontend shows the backend's health.

## Repository layout

| Path | Contents |
|---|---|
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | Design, data model, API contract and milestones |
| [`workflow-engine-backend/`](workflow-engine-backend/README.md) | Python: FastAPI API, worker, engine, migrations, tests |
| [`workflow-engine-frontend/`](workflow-engine-frontend/README.md) | TypeScript: React single-page app |

The two projects share no code. The frontend talks to the backend only over HTTP, using
types generated from the backend's OpenAPI spec.

## Start order

1. **Backend** (see its README for setup):
   ```bash
   cd workflow-engine-backend
   uv run uvicorn app.main:create_app --factory --port 8000
   ```
2. **Frontend**, in a second terminal (see its README for setup):
   ```bash
   cd workflow-engine-frontend
   npm run dev
   ```
3. Open <http://localhost:5173>.

| Component | Address |
|---|---|
| PostgreSQL 16 | Neon (URLs in `workflow-engine-backend/.env`); optional local Docker on `127.0.0.1:5433` |
| API | `http://localhost:8000` (`/api/health`, `/docs`) |
| Frontend | `http://localhost:5173` |
