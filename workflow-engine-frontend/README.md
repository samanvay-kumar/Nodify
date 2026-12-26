# workflow-engine-frontend

React single-page app for Nodify, the multi-tenant workflow orchestration platform. It is a pure client: every
validation, permission and tenant check happens in the backend, and it talks to the
backend only through `/api/*` using types generated from the backend's OpenAPI spec.

> Status: M0 scaffold. The home page shows the result of `GET /api/health`.

## Prerequisites

- Node.js 22.12 or newer (developed on Node 26) and npm
- The backend running on `http://localhost:8000` (see `../workflow-engine-backend/README.md`)

## Setup

Run every command from this directory.

```bash
npm ci                    # installs exactly what package-lock.json lists
cp .env.example .env
```

## Run

```bash
npm run dev               # http://localhost:5173 (fails if the port is taken)
```

Open <http://localhost:5173> and sign in. With the backend's demo seed, every account uses
the password `Workflow-demo-1`:

| Account | Lands on |
|---|---|
| `admin@greenfield.test`, `admin@acme.test` | Workflows (tenant admin) |
| `reviewer1@greenfield.test`, `manager1@acme.test` | Tasks (member) |
| `platform@demo.test` | Tenants (platform admin) |

The API (port 8000) and the worker must be running; see the backend README. Stop the dev
server with `Ctrl+C`.

## Scripts

| Script | What it does |
|---|---|
| `npm run dev` | Vite dev server on port 5173 |
| `npm run build` | Type-checks (`tsc -b`) and builds to `dist/` |
| `npm run preview` | Serves the `dist/` build locally |
| `npm run lint` | ESLint, failing on any warning |
| `npm run gen:api` | Regenerates `src/api/schema.d.ts` from the running backend's `/openapi.json` |

Run `npm run gen:api` after every backend API change and commit the regenerated file
with the code that uses it. It reads `VITE_API_BASE_URL` from the shell (not from `.env`)
and defaults to `http://localhost:8000`.

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `VITE_API_BASE_URL` | `http://localhost:8000` | Backend base URL, without `/api`. Bundled into the browser build, so never put secrets in `VITE_*` variables. |

## Code layout

Code is grouped by feature. Each feature has an `api.ts` with its TanStack Query hooks and
one file per page.

| Path | Responsibility |
|---|---|
| `src/api/client.ts` | The only `fetch` caller: base URL, session token, 401 handling, uploads, downloads and mapping errors to `ApiError` |
| `src/api/schema.d.ts` | Generated API types; never edit by hand |
| `src/api/types.ts` | Short aliases for the generated types |
| `src/components/` | App shell (sidebar, role guards), shared UI controls and icons |
| `src/features/auth/` | Login and the session query; signing in or out clears all cached tenant data |
| `src/features/workflows/` | Workflow list and management, run history |
| `src/features/builder/` | Workflow builder: React Flow canvas, step chooser, configuration panel with variable picker, versions |
| `src/features/tasks/` | Task inbox, dynamic task forms, file uploads, notifications |
| `src/features/admin/` | Users (with reassignment), task types, settings, audit log |
| `src/features/platform/` | Tenant administration for platform admins |
| `src/lib/utils.ts` | Formatting and error-to-field mapping |
| `src/lib/theme.ts` | Light, dark or system theme; `index.html` applies the saved choice before first paint |
| `src/router.tsx` | Route table; the builder is loaded on demand |

Role guards only choose what to render. The API enforces every permission and tenant rule.
