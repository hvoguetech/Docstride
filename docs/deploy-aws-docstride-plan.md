# Docstride on AWS: deployment plan (standalone stack)

Status: **proposal**, 2026-11-30. Nothing here is provisioned yet.

## 1. Goal and scope

Run Docstride on AWS as its **own isolated stack**, with no shared load balancer, cluster, database or
secrets with ROS or with the existing Atlas deployment on `ros-production` (`docs/deploy-aws.md`). Two
environments, **staging** and **production**, are built from the same infrastructure code and deployed
by CI from GitHub.

The plan reuses what the Atlas-on-AWS rollout already proved (service sizing, x86 vs arm64, the
migrate-task pattern, the JSON CORS list, LB stickiness for collab). It fixes what that rollout did by
hand: everything is in Terraform, deploys are automated, and production is Multi-AZ with backups and
alarms.

**Out of scope:** migrating data from Railway or from Atlas (this is a fresh environment, like the
Atlas rollout), Semantica (its source isn't in this repo and its flags are off), and Activepieces (it
stays external unless decided otherwise; see §11).

## 2. Decisions to confirm before building

| # | Decision | Recommendation |
|---|---|---|
| D1 | AWS account | A **new account** per environment (`docstride-staging`, `docstride-prod`) under the existing AWS Organization. The fallback is one new account with a separate VPC per env. **Not** 780604660019. |
| D2 | Region | `ap-south-1` (Mumbai), the same as ROS and Atlas, so latency and team familiarity carry over. |
| D3 | Domain | A dedicated domain or subdomain (e.g. `docstride.<domain>`) delegated to a **Route 53** hosted zone in the prod account, so ACM validation and DNS live in Terraform. (revora.dev is hosted outside AWS, which forced manual CNAMEs for Atlas.) |
| D4 | IaC tool | **Terraform** (S3 + DynamoDB state, one state per env), with modules shared between envs. |
| D5 | Compute | **ECS on Fargate**. Matches Atlas, so there are no nodes to patch. EKS is not justified at this scale. |
| D6 | Which services ship on day 1 | Core: web, api, worker, mcp, hocuspocus, litellm, parse-svc, graph-svc + falkordb, openfga, freestyle. Optional: docs (currently excluded from the pnpm workspace). |

## 3. Target architecture

```
                    Route 53 (docstride.<domain>)
                              │
                     AWS WAF (managed rules, rate limit)
                              │
            ┌──── ALB (public subnets, 2–3 AZs, HTTPS only, ACM cert) ────┐
            │ host rules: app. / api. / mcp. / collab. / llm. / docs.     │
            ▼                                                              │
  ┌──────────────────────── ECS Fargate cluster `docstride-<env>` ─────────┴──────────┐
  │  private subnets · ECS Service Connect namespace `docstride.internal`             │
  │                                                                                   │
  │  web ─────▶ api (×2+) ◀──── mcp            hocuspocus (sticky)                    │
  │              │  │  └──────▶ litellm ─────▶ Anthropic / OpenAI (via NAT)           │
  │              │  ├─────────▶ parse-svc, graph-svc ──▶ falkordb (EFS)               │
  │              │  ├─────────▶ openfga, freestyle                                    │
  │   worker (celery -B) ──────┘                                                      │
  └───────┬───────────────┬───────────────────┬───────────────────────────────────────┘
          ▼               ▼                   ▼
  RDS Postgres 16   ElastiCache (Valkey)   S3 files bucket (task-role auth)
  (isolated subnets, Multi-AZ in prod)     + EFS (falkordb data)

  Secrets Manager · ECR · CloudWatch Logs/Alarms · GitHub Actions (OIDC) → ECR → ECS
```

### 3.1 Network

- VPC `/16` per environment. Three subnet tiers per AZ: **public** (ALB, NAT), **private-app** (ECS
  tasks), **isolated-data** (RDS, ElastiCache, EFS; no route to the internet).
- AZs: 3 in prod, 2 in staging.
- NAT: one per AZ in prod; a single NAT in staging to save cost.
- VPC endpoints: S3 (gateway); ECR api/dkr, Secrets Manager and CloudWatch Logs (interface). These
  keep image pulls and secret reads off NAT, which saves cost and removes a failure point.
- Security groups: `alb` (443 from the internet) → `app` (container ports from the ALB only; app↔app
  on the service mesh) → `db` / `redis` / `efs` (from `app` only).

### 3.2 Services (ECS Fargate)

Ports and commands come from the Dockerfiles and `railway.json` files. Sizes start from what worked on
`ros-production`.

| Service | Image source | Port | Exposure | Start command | Prod size (vCPU/GB × tasks) | Arch |
|---|---|---|---|---|---|---|
| web | `apps/web` | 3000 | `app.` | `node server.js` | 0.5/1 × 2 | arm64 |
| api | `apps/api` | 4000 | `api.` (health `/health`) | `uvicorn app.main:app --workers 2` | 1/2 × 2–6 (autoscale) | arm64 |
| worker | `apps/api` | — | none | `celery -A … worker -B` ¹ | 1/2 × 1 | arm64 |
| mcp | `apps/mcp` | 8000 | `mcp.` (`/mcp`, streamable-http) | `python server.py` | 0.5/1 × 2 | arm64 |
| hocuspocus | `hocuspocus/` | 3000 | `collab.` (wss, **stickiness on**) | `node server.js` (health `/healthz`) | 0.5/1 × 2 | arm64 |
| litellm | `apps/litellm-proxy` | 4000 | internal; `llm.` optional | config.yaml, 2 workers | **1/3** × 2 | **x86** |
| parse-svc | `apps/parse-svc` | 8000 | internal | uvicorn | 1/4 × 1 (Docling needs memory) | arm64 |
| graph-svc | `apps/graph-svc` | 8000 | internal | uvicorn | 0.5/1 × 1 | arm64 |
| falkordb | upstream image | 6379 | internal | — | 1/2 × 1, data on EFS | **x86** |
| openfga | upstream image | 8080 | internal | preshared key, DB `openfga` | 0.25/0.5 × 2 | arm64 |
| freestyle | `freestyle-svc/` | 3000 ² | internal | `node dist/server.js` (health `/healthz`) | 0.5/1 × 1 | arm64 |
| docs (optional) | `apps/docs` | 3100 | `docs.` (basePath `/docs`) | `node server.js` | 0.25/0.5 × 1 | arm64 |

¹ Copy the exact worker command from the current `atlas-production-worker` task definition. A single
`-B` (beat) instance is required. Never scale the worker past 1 while it embeds beat; if more
throughput is needed, split it into `worker` (N tasks) and `beat` (1 task).
² Atlas registered freestyle on 8080 in Cloud Map. Confirm the port the server actually listens on
(the Dockerfile says `EXPOSE 3000`).

Staging uses the same services at 1 task each and roughly half the CPU/memory, except litellm, which
keeps 3 GB (2 workers OOM'd at 1 GB).

All services get: the ECS deployment circuit breaker with rollback, `minimumHealthyPercent=100` for
public services, container health checks, and `awslogs` to `/docstride/<env>/<service>`.

### 3.3 Data

| Resource | Staging | Production |
|---|---|---|
| **RDS PostgreSQL 16** (`pgvector`, `ltree`, `pg_trgm`, `uuid-ossp`, `pgcrypto` are all available on RDS) | db.t4g.small, single-AZ, 7-day backups | db.m7g.large (or t4g.medium to start), **Multi-AZ**, 14–35-day PITR, deletion protection, Performance Insights, encrypted with KMS |
| Databases on the instance | `docstride`, `litellm`, `openfga` | same |
| **ElastiCache Valkey/Redis 7** (Celery broker and result backend, run-stream fanout) | cache.t4g.micro, 1 node | cache.t4g.small, primary + replica, Multi-AZ auto-failover, TLS |
| **S3** files bucket | `docstride-staging-files-<acct>` | `docstride-prod-files-<acct>`: versioning, SSE-KMS, Block Public Access, lifecycle to IA after 90 days |
| **EFS** (FalkorDB persistence) | 1 access point `/falkordb` | same + AWS Backup daily |

The api uses `STORAGE_DRIVER=s3`, `S3_BUCKET=…`, `S3_REGION=ap-south-1` and `S3_USE_IAM_ROLE=true`. No
static S3 keys exist anywhere; the task role grants only that bucket.

### 3.4 Edge, TLS, DNS

- A Route 53 hosted zone for the Docstride domain. Records are ALB aliases for `app`, `api`, `mcp`,
  `collab`, `llm` (optional) and `docs` (optional), per env (`*.staging.` prefix for staging).
- One ACM certificate per env (wildcard or SAN), DNS-validated automatically by Terraform.
- ALB: an HTTPS listener with a TLS 1.2+ policy, an HTTP→HTTPS redirect, one target group per public
  service, and an idle timeout of at least 3600s (hocuspocus websockets and MCP streaming need it).
- AWS WAF on the ALB: the AWS managed Common, KnownBadInputs and IP-reputation rule sets, plus a
  rate-based rule. Exclude the webhook paths (`/api/v1/github/webhooks`, Slack, Linear) from
  body-inspection rules that would break signature checks.
- Optional later: CloudFront in front of `app.` for static asset caching.

### 3.5 Secrets and configuration

- Secrets Manager, one JSON secret per env (`docstride/<env>/app`), with keys mirroring the 32-key
  `atlas-production/app` layout, plus an RDS-managed master password (`manage_master_user_password`).
- Terraform creates the secret **shell** only and never sets values. Values are filled once by a
  `scripts/aws/docstride_secrets_sync.py` adapted from `atlas_secrets_sync.py`. It generates the
  internal tokens (`SECRET_KEY`, `JWT_SECRET`, `JWT_REFRESH_SECRET`, `PARSE_SVC_TOKEN`,
  `GRAPH_SVC_TOKEN`, `FREESTYLE_SERVICE_SECRET`, `FGA_API_TOKEN`, `LITELLM_MASTER_KEY`,
  `LITELLM_SALT_KEY`) and takes third-party keys from an operator-supplied file. It does not read
  them from Railway, because Docstride should have its **own** GitHub App, Google OAuth client and LLM
  keys.
- ECS injects individual keys via `secrets: valueFrom: <arn>:KEY::`, so no secrets live in task
  definitions or images.
- Non-secret config goes in plain task-definition env vars, managed in Terraform: feature flags,
  URLs, `DEBUG=false`, `LOG_LEVEL=INFO`, `BACKEND_CORS_ORIGINS='["https://app.docstride…"]'` (**it
  must be a JSON list**), `FRONTEND_BASE_URL`, the OAuth redirect URIs, and the internal URLs
  (`http://parse-svc.docstride.internal:8000`, …).
- `JWT_SECRET`, `SECRET_KEY` and `JWT_REFRESH_SECRET` **must** be set explicitly. Otherwise
  `config.py` generates a random value per process, and multiple uvicorn workers or tasks reject each
  other's tokens with intermittent 401s.

## 4. Build and release pipeline (GitHub Actions)

```
PR ──▶ ci.yml (existing: mappers + API tests) ──▶ merge to main
                                                     │
                     deploy-staging.yml (auto)       ▼
   ┌───────────────────────────────────────────────────────────────────────┐
   │ 1. OIDC assume-role (no long-lived AWS keys)                          │
   │ 2. Detect changed services (path filters) → build only those          │
   │ 3. docker buildx (arm64 / amd64 per service), tag = git SHA, push ECR │
   │ 4. Render new task-def revisions (image = :SHA)                       │
   │ 5. Run `migrate` one-off task (python provision.py) → wait → exit 0   │
   │ 6. ecs update-service per changed service → wait services-stable      │
   │ 7. Smoke test: /health, web /, mcp handshake                          │
   └───────────────────────────────────────────────────────────────────────┘
                                                     │
                      deploy-prod.yml: on release tag `v*`, GitHub Environment
                      "production" with required reviewers; promotes the
                      SAME image SHAs from staging (no rebuild), except web
```

Notes:
- **Web is built per environment.** `NEXT_PUBLIC_API_URL` is a build arg baked into the Next.js
  bundle, so staging and prod need separate web images (`web:<sha>-staging`, `web:<sha>-prod`). Every
  other image is environment-agnostic and is promoted as-is.
- **Migrations:** `migrate` is a task definition that reuses the api image and runs
  `python provision.py` (idempotent Alembic `upgrade head`). It replaces Railway's `preDeployCommand`.
  Migrations must stay backward-compatible with the previous api revision (expand → deploy →
  contract), because old and new tasks overlap during a rolling deploy.
- ECR: one repo per service, scan-on-push, immutable tags, and a lifecycle policy that keeps the last
  30 images.
- The deploy role is scoped to `ecr:*` on Docstride repos, `ecs:RegisterTaskDefinition`, `ecs:RunTask`,
  `ecs:UpdateService` and `ecs:Describe*` on the Docstride cluster, and `iam:PassRole` on the two task
  roles.
- Terraform runs in its own workflow (`infra.yml`): `plan` on PR (posted as a comment) and `apply` on
  merge, staging first and then prod behind an approval.
- `scripts/deploy.sh` (Railway) is untouched. Add a thin `scripts/aws/deploy.sh` that triggers the
  workflow (`gh workflow run`) for manual or hotfix deploys, so people don't push images by hand.

## 5. IAM

| Role | Used by | Permissions |
|---|---|---|
| `docstride-<env>-ecs-execution` | ECS agent | pull from ECR, write logs, read `docstride/<env>/*` secrets, KMS decrypt |
| `docstride-<env>-app` | api, worker, mcp task role | S3 read/write on the files bucket only |
| `docstride-<env>-falkordb` | falkordb task role | EFS client mount/write on its access point |
| `docstride-<env>-gha-deploy` | GitHub OIDC (`repo:hvoguetech/Docstride:environment:<env>`) | deploy scope from §4 |
| `docstride-<env>-gha-terraform` | GitHub OIDC (infra workflow only) | broad, but limited to that env's account |

Enable ECS Exec on the app role for break-glass debugging, with session logging to CloudWatch.

## 6. Observability

- **Logs:** CloudWatch `/docstride/<env>/<service>`, 30 days (staging 14), with an optional
  subscription to Datadog if the team standardises there.
- **Metrics:** Container Insights on the cluster, plus RDS Performance Insights.
- **Alarms (SNS → Slack/email):**
  - ALB 5xx rate > 2% over 5 min; target response p95 > 2s.
  - Unhealthy host count > 0 on any target group for 5 min.
  - ECS running count < desired for 10 min; any deployment rolled back by the circuit breaker.
  - RDS CPU > 80%, free storage < 15%, connection count > 80% of max, replica lag.
  - ElastiCache memory > 80%, evictions > 0.
  - Celery: the worker has no heartbeat (log metric filter on the beat/reaper loop), and the queue
    depth grows.
  - litellm task restarts (OOM).
- **Uptime:** Route 53 health checks (or CloudWatch Synthetics) on `api./health` and `app./`.

## 7. Security baseline

- Org-level guardrails: GuardDuty, Security Hub (AWS Foundational benchmark), CloudTrail to a
  log-archive account, AWS Config.
- Everything encrypted at rest with KMS (RDS, ElastiCache, S3, EFS, Secrets, logs); TLS in transit,
  including Redis.
- No public IPs on tasks. RDS and Redis sit in isolated subnets. Only the ALB is internet-facing.
- WAF as in §3.4. Login and auth rate limiting stays in the app (`RATE_LIMIT_PER_MINUTE`).
- ECR image scanning, plus `trivy` in CI on Dockerfiles before push.
- `DEBUG=false` in every AWS env (the default `true` turns on SQL echo).

## 8. Backup and disaster recovery

| Asset | Mechanism | RPO / RTO target |
|---|---|---|
| Postgres | RDS automated backups + PITR (prod 14–35 d), Multi-AZ failover, weekly snapshot copied to a second region (`ap-southeast-1`) | RPO 5 min / RTO < 1 h (in-region) |
| S3 files | Versioning; optional Cross-Region Replication | RPO ≈ 0 |
| FalkorDB (EFS) | AWS Backup daily, 14 d. It is a derived graph and can be rebuilt by graph-svc reconcile. | RPO 24 h |
| Redis | Not backed up. It holds the broker and transient state only. | n/a |
| Infra | Terraform state (versioned S3) lets the whole stack be recreated | RTO hours |

Run a **restore drill** before go-live: restore RDS PITR to a new instance and point staging at it.

## 9. Rough monthly cost (ap-south-1, on-demand, before Savings Plans)

| Item | Staging | Production |
|---|---|---|
| Fargate (all services, arm64 where possible) | ~$110 | ~$330 |
| RDS | ~$30 (t4g.small single-AZ) | ~$140 (t4g.medium Multi-AZ) to ~$330 (m7g.large Multi-AZ) |
| ElastiCache | ~$12 | ~$50 |
| NAT gateways + data | ~$40 | ~$110 (3 AZ) |
| ALB + WAF | ~$35 | ~$45 |
| VPC interface endpoints | ~$30 | ~$45 |
| S3, EFS, logs, ECR, Secrets, Route 53 | ~$15 | ~$40 |
| **Total** | **~$270** | **~$760 to ~$950** |

LLM API spend (via litellm) is separate and usage-driven. A 1-year Compute Savings Plan cuts Fargate
by about 20–30%. These are estimates to size the decision; confirm them with AWS Pricing Calculator
once D1–D6 are settled.

## 10. Rollout phases

| Phase | Work | Exit criteria | Est. |
|---|---|---|---|
| **0. Decide** | Settle D1–D6; create accounts; delegate the domain to Route 53; create the GitHub Environments | Accounts exist; the domain resolves through Route 53 | 1–2 d |
| **1. Foundation (Terraform)** | State bucket; VPC/subnets/NAT/endpoints; KMS; ECR repos; ACM; ALB + WAF; Route 53 records; IAM roles incl. GitHub OIDC | `terraform apply` is clean in staging; the cert is ISSUED | 3–4 d |
| **2. Data** | RDS + extensions + the 3 databases; ElastiCache; S3; EFS; secret shells; run `docstride_secrets_sync.py` | The migrate task reaches Alembic head on an empty DB | 2 d |
| **3. Services (staging)** | Task defs + services for all §3.2 services; Service Connect; OpenFGA store/model bootstrap via a migrate-task override | Every service is healthy; you can sign up and log in, create an issue, upload a file, edit collaboratively in two browsers, run an agent/LLM call through litellm, parse a doc, and connect an MCP client | 4–5 d |
| **4. CI/CD** | `deploy-staging.yml`, `deploy-prod.yml`, `infra.yml`; smoke tests; `scripts/aws/deploy.sh` | A merge to main auto-deploys staging; a tag + approval deploys prod with the same SHAs | 2–3 d |
| **5. Prod build-out + hardening** | Apply prod (Multi-AZ, autoscaling, alarms, backups, GuardDuty/Security Hub); register the Docstride GitHub App, Google OAuth and Slack callbacks against prod URLs; restore drill; light load test of api + hocuspocus | Alarms fire in a test; the restore drill passes; a load test at 2× expected peak shows no errors | 3–4 d |
| **6. Go-live** | DNS cutover / announce; watch for 48 h; write `docs/deploy-aws-docstride.md` as a runbook (like `deploy-aws.md`) | Stable for 48 h with no Sev-1 | 1 d + watch |

Total: about **3–4 weeks** for one engineer, and less if phases 1–2 overlap with 3.

## 11. Open questions and known gotchas

1. **Beads / Dolt.** The api image ships an embedded Dolt DB (`BEADS_DIR`), and Railway docs say it
   needs a persistent volume. `deploy-aws.md` doesn't mention it for Atlas. Decide whether Docstride
   needs it. If yes, mount EFS at `/app/.beads` on the api (single writer → api must not autoscale
   past 1 without moving Dolt to a server). If no, document that it's disabled.
2. **Activepieces.** It is currently a shared Railway instance. Options: keep it external (simplest),
   self-host it on ECS (+1 service, Postgres DB, Redis), or turn connectors off at launch
   (`CONNECTOR_AGENTS_ENABLED=false`).
3. **Third-party callbacks.** GitHub App webhook/setup, GitHub OAuth, Google OAuth, Slack OAuth/events
   and connector OAuth all need Docstride-owned apps with the new `api.` URLs. Allow lead time for
   Google OAuth verification.
4. **Email.** `SMTP_*` / `EMAIL_FROM` are unset in the Atlas setup. Use Amazon SES in ap-south-1
   (verify the domain, request production access) if invites or notifications are needed at launch.
5. **Branding.** `config.py` defaults to `PROJECT_NAME="Ramanaos"` and `EMAIL_FROM_NAME="Revora"`.
   Set Docstride values via env vars.
6. **External SaaS dependencies.** Neon, E2B, Freestyle, Supabase preview, Onyx and Inngest (off by
   default) each need Docstride credentials, or the feature flag off, for launch.
7. **litellm image.** It tracks `main-stable` (a moving tag). Pin it to a digest in the Dockerfile
   before prod.
8. **Freestyle port** and the **worker command**: confirm them (§3.2 footnotes).
9. **Docs app.** It is excluded from the pnpm workspace (React 19 conflict). Ship it only if docs work
   resumes.

## 12. Repo changes this plan implies

```
infra/terraform/
  modules/{network,ecs-service,rds,redis,s3,efs,alb,waf,iam-oidc,observability}/
  envs/staging/   envs/prod/          # backend + tfvars per env
.github/workflows/
  infra.yml  deploy-staging.yml  deploy-prod.yml
scripts/aws/
  docstride_secrets_sync.py  deploy.sh
docs/
  deploy-aws-docstride.md            # runbook, written after go-live
```
