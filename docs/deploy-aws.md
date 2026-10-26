# Atlas on AWS — `ros-production` cluster

A fresh, separate Atlas environment (no data from Railway) running alongside ROS in AWS account
`780604660019`, region `ap-south-1`. Every Atlas resource is tagged `app=atlas`; ROS's resources are
untouched except for two host rules and one certificate added to its load balancer's HTTPS listener.

| Service (ECS, cluster `ros-production`) | Reached at | Notes |
|---|---|---|
| `atlas-web` | https://atlas.revora.dev | Next.js, port 3000 |
| `atlas-api` (2) | https://api.atlas.revora.dev | port 4000, health `/health`; all Railway flags mirrored (Semantica off) |
| `atlas-worker` | — | `celery … worker -B` (jobs + beat) |
| `atlas-mcp` | https://mcp.atlas.revora.dev/mcp | streamable-http; `GPM_API_URL=https://api.atlas.revora.dev` |
| `atlas-hocuspocus` | wss://collab.atlas.revora.dev | real-time collab; verifies the API's `JWT_SECRET`; LB stickiness on |
| `atlas-litellm` | https://llm.atlas.revora.dev, `litellm.atlas.internal:4000` | x86; 1 vCPU / 3 GB (2 workers OOM'd at 1 GB); spend DB `litellm` |
| `atlas-docs` | https://docs.atlas.revora.dev/docs | basePath `/docs` (health path) |
| `atlas-parse-svc` | `parse-svc.atlas.internal:8000` | private |
| `atlas-graph-svc` | `graph-svc.atlas.internal:8000` | private; FalkorDB + LLM via litellm |
| `atlas-openfga` | `openfga.atlas.internal:8080` | private; preshared key; DB `openfga`; store `01M5V9F252JR5TYKBHCW6W49Y7`, model `01M5V9F275TVF2VFAVCMTT74KS` |
| `atlas-freestyle` | `freestyle.atlas.internal:8080` | private |
| `atlas-falkordb` | `falkordb.atlas.internal:6379` | x86; data on EFS `fs-0e7d50fa95d77e32e` (access point `/falkordb`) |

Not mirrored: Semantica (`semantica`, `-svc`, `-gateway` — source not in this repo; flags off), and
`atlas-orchestrator` / `radiant-flexibility` (never deployed on Railway). Activepieces stays the shared
Railway instance.

| Shared resource | |
|---|---|
| Load balancer | ROS's `ros-production` ALB, HTTPS listener rules 100–150 (one per Atlas host); ROS rules 5–20 untouched |
| Private DNS | Cloud Map namespace `atlas.internal` |
| Database | RDS `atlas-production` — Postgres 16, db.t4g.medium, databases `atlas`, `litellm`, `openfga`; deletion protection |
| Redis | ElastiCache `atlas-production` (cache.t4g.micro) |
| Files | S3 `atlas-production-files-780604660019` via the task role (`S3_USE_IAM_ROLE=true`) |
| Secrets | `atlas-production/app` (32 keys — filled by `scripts/aws/atlas_secrets_sync.py`), `atlas-production/db-password` |
| IAM | `atlas-production-ecs-execution`, `atlas-production-app` (S3 bucket only) |
| Security groups | `atlas-production-tasks` (ALB → 3000-4000, 8000; tasks ↔ tasks), `-db`, `-redis`, `-efs` |
| Images / logs | ECR `atlas-*`; CloudWatch `/atlas/production` (30 days) |
| Certificate | ACM `8f67a54d-…` for all six hostnames (DNS-validated) |

## DNS (revora.dev is hosted outside this AWS account)

| Name | Type | Value |
|---|---|---|
| `_3e81cdf59394dc10228cc00ffd7ccfe7.atlas.revora.dev` | CNAME | `_99cc0b8d779cd94f2282cf0154b399e2.wzccmgtwzk.acm-validations.aws` |
| `_95f6fc471b582b4b03dd8cf0b766a394.api.atlas.revora.dev` | CNAME | `_32e258eb700ef42d65c74359582021dd.wzccmgtwzk.acm-validations.aws` |
| `_df97055b3b61884602153fa185baafda.mcp.atlas.revora.dev` | CNAME | `_835ab78db1d1604a4f222a85b1ccc991.wzccmgtwzk.acm-validations.aws` |
| `_15a5ad84b68d23ef095adc7932808bcb.collab.atlas.revora.dev` | CNAME | `_d59896a933a5c6da83719a9526464b0a.wzccmgtwzk.acm-validations.aws` |
| `_d0d93bfe6c58c2834cac717518910e19.docs.atlas.revora.dev` | CNAME | `_de1c5a11c75b65c2a64be7404fbae87c.wzccmgtwzk.acm-validations.aws` |
| `_d2b1433ce9e5527407b95381396b5d60.llm.atlas.revora.dev` | CNAME | `_93b137279f4e59fa5cfdab689d55b2df.wzccmgtwzk.acm-validations.aws` |
| `atlas`, `api.atlas`, `mcp.atlas`, `collab.atlas`, `docs.atlas`, `llm.atlas` (`.revora.dev`) | CNAME | `ros-production-1559903257.ap-south-1.elb.amazonaws.com` |

Once the certificate is `ISSUED`, attach it to the listener (SNI):

```bash
aws elbv2 add-listener-certificates --region ap-south-1 \
  --listener-arn arn:aws:elasticloadbalancing:ap-south-1:780604660019:listener/app/ros-production/55192db6be1146bb/4da66e5e2ec5c92e \
  --certificates CertificateArn=arn:aws:acm:ap-south-1:780604660019:certificate/8f67a54d-70e8-4ea3-ac03-0a71824f9d40
```

## Redeploy

```bash
R=ap-south-1; E=780604660019.dkr.ecr.$R.amazonaws.com; SHA=$(git rev-parse --short HEAD)
aws ecr get-login-password --region $R | docker login --username AWS --password-stdin $E
docker build --platform linux/arm64 -t $E/atlas-api:$SHA apps/api && docker push $E/atlas-api:$SHA
docker build --platform linux/arm64 --build-arg NEXT_PUBLIC_API_URL=https://api.atlas.revora.dev \
  -t $E/atlas-web:$SHA apps/web && docker push $E/atlas-web:$SHA
# Register new task-definition revisions with the new image tag (copy the current revision,
# change `image`), run `atlas-production-migrate` once (it applies pending Alembic migrations;
# a no-op when at head), then:
aws ecs update-service --region $R --cluster ros-production --service atlas-api    --task-definition atlas-production-api
aws ecs update-service --region $R --cluster ros-production --service atlas-worker --task-definition atlas-production-worker
aws ecs update-service --region $R --cluster ros-production --service atlas-web    --task-definition atlas-production-web
```

Deployments use the ECS circuit breaker with rollback. Notes:
- `BACKEND_CORS_ORIGINS` must be a JSON list (`["https://atlas.revora.dev"]`) — pydantic-settings
  parses list fields as JSON.
- `DEBUG=false` in production (the default `true` turns on SQL echo).
- Signup is open; the first account is created through the UI.
- Callbacks registered to Railway URLs (GitHub App webhook, Google OAuth redirect, connector OAuth)
  need the `api.atlas.revora.dev` equivalents added in those providers before they work on AWS.
- Internal one-off jobs (DB creation, FGA bootstrap, probes) run as `atlas-production-migrate` tasks
  with a command override — secrets are injected by ECS, never handled locally.
