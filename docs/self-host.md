# Self-hosting ros (local, single-machine)

The **local edition** runs the whole product on one machine with one command — no Redis,
no object store, no OpenFGA, no cloud sandbox. It is the base of the open-core model
(epic #429): the same code that runs in production, with the managed/multi-user pieces
simply left off (`EDITION=local`).

## What you need
- Docker + Docker Compose
- An **Anthropic API key** (for spec drafting + the coding agent). Everything else is optional.

## Quickstart
```bash
cp .env.local.example .env.local     # then put your ANTHROPIC_API_KEY in it
docker compose -f docker-compose.local.yml up --build
```
Then open **http://localhost:3000** and sign in with the seeded account
(default `you@local` / `password123` — set your own in `.env.local` before the first run).

That's it. On first boot the API container:
1. runs the database migrations (`provision.py`),
2. seeds one user + one workspace (`seed_local.py`, idempotent),
3. starts serving on `:4000`; the web app is on `:3000`.

## What `EDITION=local` changes
Only the boundary — the business logic is identical to production:
- **Agent runs dispatch in-process** (no Redis and no separate Celery worker).
- Blobs are stored on a local volume (`STORAGE_DRIVER=local`).
- Authorization is Casbin only (`RBAC_FGA_ENABLED=false`, no OpenFGA service).
- Run streaming is in-process (`RUN_STREAM_FANOUT=memory`).
- No E2B orchestrator / Freestyle / Neon — the **in-process coding agent** runs read/edit/bash
  inside its workspace directory (`CODING_AGENT_WORKSPACE_ROOT=/workspaces`).

Postgres (with `pgvector` + `ltree`) is bundled as a container so the DB, vector-search, and
full-text code path is exactly the same as production — no divergence.

## Bring your own LLM
Put keys in `.env.local`:
- `ANTHROPIC_API_KEY` — required for drafting + the coding agent.
- `OPENAI_API_KEY` — optional; enables dedup / known-issue features.

## Notes & limits (this milestone)
- This is **single-user**: a friendlier no-login local sign-in (a single `LocalPrincipal`)
  and the multi-user extension arrive in later milestones (#431, #432).
- The **MCP server** (`apps/mcp`) is an optional client and is not started by default — it
  needs a `GPM_API_KEY` minted for the seeded user. Enable it once token issuance is wired.
- Change `SECRET_KEY` / `JWT_SECRET` / `JWT_REFRESH_SECRET` in the compose file for any
  non-throwaway or shared host.
