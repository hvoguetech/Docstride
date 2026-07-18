# freestyle-svc

Minimal, **standalone** Freestyle preview service (atlas #259) — decoupled from the E2B orchestrator.

It does one thing: provision a Freestyle VM that **clones a repo, runs its dev server, and serves it
on a preview domain** — the interactive full-stack preview route. The API (`apps/api`) reaches it
over the private network the same way it reaches the E2B orchestrator, but this service needs
**only** `FREESTYLE_API_KEY` + a shared secret — no E2B, Redis, or state store.

## Why a separate service?

Freestyle's SDK is Node; the API is Python. Rather than guess Freestyle's REST API from Python, the
Node integration lives here. Keeping it separate from the E2B orchestrator means the Freestyle
(interactive) route can be deployed and iterated **independently** of the autonomous E2B path — and
the security-sensitive `FREESTYLE_API_KEY` stays in this one control-plane service, never in a VM.

## Flow

1. `vms.create({ persistence: "persistent" })` → a warm VM + its `domains[]`.
2. `domains.mappings.create({ domain, vmId, vmPort })` → route the domain to the app's dev port.
3. In-VM boot (`vm.exec` + `vm.fs`): clone the repo, inject env (Neon `DATABASE_URL`), `npm install`,
   start the dev server bound to `0.0.0.0:<port>`, detached.

`POST /preview` returns the preview URL **immediately** (the domain exists in seconds); the
minutes-long clone/install/dev boot runs in the background and is reported by `GET /preview/:id/status`.

## Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/healthz` | liveness (no auth) |
| POST | `/preview` | provision → `{ previewUrl, vmId, domains }` |
| GET | `/preview/:vmId/status` | in-VM boot progress `{ state, ready, log }` |
| POST | `/preview/:vmId/commit-push` | commit + push a branch from the VM (promote gate) |
| DELETE | `/preview/:vmId` | tear down the VM |

All but `/healthz` require `Authorization: Bearer <FREESTYLE_SERVICE_SECRET>`.

## Env

See `env.example`. Required: `FREESTYLE_API_KEY`, `FREESTYLE_SERVICE_SECRET`.

## Deploy (Railway)

Dockerfile build; healthcheck `/healthz`. Run private (no public domain). The API points at it via
`FREESTYLE_SERVICE_URL=http://freestyle-svc.railway.internal:<port>` + `FREESTYLE_SERVICE_SECRET`.

## ⚠️ Live-iteration points

The in-VM boot has three things to verify against real Freestyle on first deploy, isolated in
`src/freestyle.ts`:
- dev-server **detach** reliability (survives `exec` returning),
- **host binding** to `0.0.0.0` (so the domain mapping can reach it),
- the **domain→port mapping** actually serving `:<devPort>`.

Framework-specific dev commands: `PREVIEW_START_COMMAND` / per-request `startCommand` override the
default `npm run dev` (e.g. Vite needs `npm run dev -- --host 0.0.0.0`).
