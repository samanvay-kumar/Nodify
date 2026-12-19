# workflow-engine-frontend

React single-page app for the multi-tenant workflow engine. It is a pure client: every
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

Open <http://localhost:5173>. It shows `API status: ok` when the backend is reachable and
allows this origin, otherwise `API unreachable: …`. Stop it with `Ctrl+C`.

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

| Path | Responsibility |
|---|---|
| `src/api/client.ts` | The only `fetch` caller: base URL and mapping of errors to `ApiError` |
| `src/api/schema.d.ts` | Generated API types; never edit by hand |
| `src/api/hooks/` | TanStack Query hooks, one per server resource |
| `src/pages/` | Route components |
| `src/router.tsx` | Route table |
