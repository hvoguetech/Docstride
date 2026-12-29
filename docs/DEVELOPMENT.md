# Developing Docstride

This is the contributor guide: how to run Docstride from source, how the repository is laid out,
and how to run the tests. If you only want to *use* Docstride, start with the
[README](../README.md).

## What's in the repository

```
apps/
  api/          FastAPI backend (Python): REST API, the MCP server agents use (app/mcp_server.py,
                served at /mcp), Alembic migrations, background jobs
  web/          Next.js frontend (TypeScript): the app people review specs in
  docs/         Documentation site (Next.js)
  graph-svc/    Knowledge-graph service (FalkorDB) behind the spec graph tools
  parse-svc/    PDF / Word / PPTX → markdown parsing (Docling)
  litellm-proxy/ Model proxy configuration
packages/
  web-shared/   Shared frontend utilities
  cli/          `ros` CLI: installs a repo's managed skills into .claude/
plugins/
  docstride/    The Claude Code plugin: brainstorm-prd skill + MCP server config
.claude-plugin/
  marketplace.json  Lets `/plugin marketplace add hvoguetech/Docstride` find the plugin
docker-compose.yml       The whole platform: postgres, api (with MCP), web
```

## Tech stack

- **Backend:** FastAPI, SQLAlchemy, Alembic, PostgreSQL (pgvector, ltree), Celery tasks (run
  in-process locally; Redis + a worker in larger deployments), JWT auth with refresh tokens.
- **Frontend:** Next.js 15 (App Router), React 18, TypeScript, Tailwind CSS, shadcn/ui,
  TanStack Query, @dnd-kit, Tiptap.
- **Agents:** an MCP server built on the official `mcp` Python SDK (FastMCP), served by the API
  at `/mcp` over streamable HTTP.

## Run everything in Docker

The quickest way to a working stack:

```bash
docker compose up -d --build
```

Three containers: postgres (with pgvector), the API and the web app. The API applies migrations
and seeds the demo data when it starts, serves the MCP endpoint, and runs background jobs in its
own process, so there's no Redis or worker to run.

| Service | Address |
|---|---|
| Web | http://localhost:3000 (sign in as `alice@example.com` / `password123`) |
| API | http://localhost:4000 (interactive docs at http://localhost:4000/docs) |
| MCP server | http://localhost:4000/mcp |
| Postgres | localhost:5434 (user `postgres`, database `gh_projects_clone`) |

Stop it with `docker compose down`; add `-v` to also delete the data. Settings (AI keys,
`SEED_DEMO_DATA=false`, secrets) can go in a `.env` file next to `docker-compose.yml`; the file's
header lists them.

## Run the API and web app from source

Use this when you want hot reload. Start only Postgres in Docker (it listens on 5434 here):

```bash
docker compose up -d postgres
```

**API** (Python 3.11+):

```bash
cd apps/api
pip install -r requirements.txt
cp .env.example .env            # set DATABASE_URL to localhost:5434
export CELERY_TASK_ALWAYS_EAGER=true   # run background jobs in-process (no Redis needed)
alembic upgrade head
python seed.py                  # demo data: alice@example.com / password123
uvicorn app.main:app --reload --port 4000
```

**Web** (Node.js 20+, pnpm):

```bash
pnpm install
cp apps/web/.env.example apps/web/.env.local   # NEXT_PUBLIC_API_URL=http://localhost:4000
pnpm --filter @gh-projects-clone/web dev
```

The web app is then on http://localhost:3000, and the MCP endpoint on http://localhost:4000/mcp.
Uploads go to local disk.

## Tests

```bash
# API: needs a Postgres database (point DATABASE_URL at a scratch one)
cd apps/api && python -m pytest tests -q

# MCP server (part of the API suite; these need no database)
cd apps/api && python -m pytest tests/mcp -q

# Web
cd apps/web && pnpm test -- --run
cd apps/web && pnpm exec tsc --noEmit
```

API tests run inside a transaction that is rolled back, so they don't leave data behind, but use
a separate database from the one you develop against.

## Migrations

Migrations live in `apps/api/alembic/versions`, named `YYYY_MM_DD_NNNN_<what>.py` with a
sequential four-digit revision id. Before adding one, check the highest number on `master`:
two branches that both add the next number will clash when merged.

## Contributing

1. Follow the existing code style and patterns.
2. Write tests for new behaviour.
3. Update the docs you affect, including `docs/MCP.md` when you add an MCP tool (a test checks
   its tool list).
4. Open a pull request against `master`.
