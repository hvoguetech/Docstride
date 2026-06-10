# Railway Deployment Guide

## Architecture

```
┌─────────────┐     ┌─────────────┐     ┌──────────────┐
│   Web (Next) │────▶│  API (Fast)  │────▶│  PostgreSQL   │
│   Port 3000  │     │  Port 4000   │     │  Port 5432    │
└─────────────┘     └──────┬───────┘     └──────────────┘
                           │
                           ▼
                    ┌──────────────┐
                    │  Dolt (embed) │
                    │  .beads/      │
                    └──────────────┘
```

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

## Step 4: Deploy Web Service

```bash
cd apps/web
railway link

# Set environment variables (use the API's Railway domain)
railway variables set \
  NEXT_PUBLIC_API_URL='https://<api-service>.up.railway.app'

# Deploy
railway up
```

## Step 5: Configure CORS on API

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
