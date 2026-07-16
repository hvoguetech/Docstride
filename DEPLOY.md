# Railway Deployment Guide

## Architecture

```
┌──────────────┐     ┌─────────────┐     ┌──────────────┐
│  Web (Next)  │────▶│  API (Fast)  │────▶│  PostgreSQL   │
│  Port 3000   │     │  Port 4000   │     │  Port 5432    │
└──────┬───────┘     └──────┬───────┘     └──────────────┘
       │ proxy /docs/*      │
       ▼                    ▼
┌──────────────┐     ┌──────────────┐
│  Docs (Next) │     │ Dolt (embed) │
│  Port 3100   │     │  .beads/     │
│  basePath    │     └──────────────┘
│   /docs      │
└──────────────┘
```

The **Docs** service is a standalone Fumadocs/Next app. Users reach it at
`<web-domain>/docs` — the Web service proxies `/docs/*` to it (set via `DOCS_URL`),
so it shares the main domain and is never exposed on a separate port to users.

## Deploying changes (routine) & environments

> Steps 1–6 below are **one-time project setup**. For day-to-day deploys use the
> script — it encodes hard-won rules you must not bypass.

**Railway here is NOT git-connected.** Pushing a branch does **not** deploy anything.
Deploys are manual, via `scripts/deploy.sh`, which always ships a **committed ref from a
clean detached worktree** (never the dirty working tree — so concurrent-session changes
never leak). Commit first if you want new code shipped. Each build is verified via
`railway deployment list` because failed Railway builds are otherwise silent.

```bash
scripts/deploy.sh all                 # api mcp worker web → production (default)
scripts/deploy.sh api web             # specific services
REF=<git-ref> scripts/deploy.sh api   # deploy a specific commit/branch (default: HEAD)
```

### Environments ↔ branches (convention, not auto-deploy)

The Railway project (`delightful-flow`) has two full parallel stacks. Which one a deploy
targets is chosen by `ENVIRONMENT`, and which code ships is chosen by `REF` — the
branch↔environment pairing is a **convention we follow**, not Railway git auto-deploy:

| Environment | `ENVIRONMENT` | Branch (`REF`) | Deploy command |
|-------------|---------------|----------------|----------------|
| Production  | `production` (default) | `context-supply-chain-and-ui-fixes` (active mainline) | `scripts/deploy.sh all` |
| QA          | `qa` | `qa` | `ENVIRONMENT=qa REF=qa scripts/deploy.sh all` |

QA loop: land changes on `qa` (merge/cherry-pick a feature branch) → run the QA command
above → verify. `qa` and production diverge as you stage things in QA first. A push to
`origin/qa` alone will **not** deploy — you must run the command.

> Why convention over Railway's GitHub auto-deploy: connecting a repo can strip a service's
> `rootDirectory` and poison it to the Railpack builder ("No start command detected"). The
> script's `--path-as-root` / per-service Dockerfile handling avoids that — see the rules and
> recovery notes at the top/bottom of `scripts/deploy.sh`.

## Step 1: Create Railway Project

```bash
# Install Railway CLI
npm install -g @railway/cli

# Login
railway login

# Create project
railway init
```

## Step 2: Add PostgreSQL

In the Railway dashboard:
1. Click **"+ New"** → **"Database"** → **"PostgreSQL"**
2. Railway auto-creates `DATABASE_URL` as a service variable

## Step 3: Deploy API Service

```bash
# Link to the project
cd apps/api
railway link

# Set environment variables
railway variables set \
  DATABASE_URL='${{Postgres.DATABASE_URL}}' \
  SECRET_KEY='$(openssl rand -base64 32)' \
  JWT_SECRET='$(openssl rand -base64 32)' \
  JWT_REFRESH_SECRET='$(openssl rand -base64 32)' \
  DEBUG=false \
  LOG_LEVEL=INFO \
  STORAGE_DRIVER=local \
  BEADS_DIR=/app/.beads/embeddeddolt

# Deploy
railway up
```

## Step 4: Deploy Docs Service

The docs app builds from `apps/docs/Dockerfile` (Next standalone output) and is
already declared in `railway.toml`. Deploy it before the web service so its domain
is available for `DOCS_URL`.

`apps/docs/railway.json` pins the builder to the Dockerfile. Because the Railway
CLI archives from the **git root**, you must pass the app path as the archive root
so Railway builds with `apps/docs` (and its Dockerfile) at the root — otherwise it
falls back to monorepo auto-detection and fails:

```bash
# Create the service (one-time) and deploy from the repo root:
railway add --service docs
railway up apps/docs --path-as-root --service docs --ci

# Generate a public domain (port 3100 matches the Dockerfile's PORT):
railway domain --service docs --port 3100
# → https://docs-<...>.up.railway.app
```

No app env vars are required. The domain is only used by the Web service's proxy,
so you can keep it un-advertised or restrict it to private networking (see below).

<details>
<summary>Optional: keep docs off the public internet (private networking)</summary>

The Web service reaches docs server-side, so docs needn't be public. Instead of a
public domain, use Railway's private networking and point the Web service at
`http://docs.railway.internal:${PORT}` (the docs service's internal hostname/port).
All browser traffic still flows through the Web domain at `/docs`.
</details>

## Step 5: Deploy Web Service

```bash
cd apps/web
railway link

# Set environment variables.
#   NEXT_PUBLIC_API_URL → the API's Railway domain
#   DOCS_URL            → the Docs service domain from Step 4 (web proxies /docs/* here)
railway variables set \
  NEXT_PUBLIC_API_URL='https://<api-service>.up.railway.app' \
  DOCS_URL='https://<docs-service>.up.railway.app'

# Deploy
railway up
```

> `DOCS_URL` is read at server startup by the `rewrites()` rule in
> `apps/web/next.config.js`. If you change it later, redeploy/restart the Web
> service. It defaults to `http://localhost:3100` for local development.

## Step 6: Configure CORS on API

After deploying the web service, add the web domain to API's CORS:

```bash
cd apps/api
railway variables set \
  BACKEND_CORS_ORIGINS='https://<web-service>.up.railway.app'
```

## Environment Variables Reference

### API Service

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `DATABASE_URL` | Yes | — | PostgreSQL connection string |
| `SECRET_KEY` | Yes | auto | App secret key |
| `JWT_SECRET` | Yes | auto | JWT signing key |
| `JWT_REFRESH_SECRET` | Yes | auto | JWT refresh token key |
| `BACKEND_CORS_ORIGINS` | Yes | localhost:3000 | Comma-separated allowed origins |
| `DEBUG` | No | true | Debug mode |
| `LOG_LEVEL` | No | INFO | Logging level |
| `STORAGE_DRIVER` | No | local | File storage (local or minio) |
| `BEADS_DIR` | No | auto | Path to embedded Dolt database |
| `DOLT_HOST` | No | localhost | Dolt server host (if external) |
| `DOLT_PORT` | No | 3306 | Dolt server port |

### Web Service

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `NEXT_PUBLIC_API_URL` | Yes | http://localhost:4000 | API base URL |
| `DOCS_URL` | No | http://localhost:3100 | Docs service URL; web proxies `/docs/*` here |

### Docs Service

The docs app requires **no application environment variables** — it's a static
documentation site mounted at `/docs` (via `basePath`). Railway injects `PORT`,
which Next's standalone server honors automatically.

## Custom Domain

In Railway dashboard:
1. Go to your web service → **Settings** → **Networking**
2. Click **"Generate Domain"** for a `*.up.railway.app` URL
3. Or add a custom domain and configure DNS

## Persistent Storage (Dolt)

The embedded Dolt database uses local filesystem. On Railway, this resets on redeploy.

For production, either:
1. **Use a Railway Volume** — attach a persistent volume at `/app/.beads` in the API service settings
2. **Use external Dolt server** — set `DOLT_HOST`, `DOLT_PORT`, `DOLT_USER`, `DOLT_DB` env vars

### Attach Volume (Recommended)

In Railway dashboard:
1. Go to API service → **Settings** → **Volumes**
2. Click **"+ New Volume"**
3. Mount path: `/app/.beads`
4. This persists Dolt data across deploys

## Verify Deployment

```bash
# Check API health
curl https://<api-service>.up.railway.app/health

# Check API docs
open https://<api-service>.up.railway.app/docs

# Check frontend
open https://<web-service>.up.railway.app
```
