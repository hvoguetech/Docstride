# Atlas on AWS — `ros-production` cluster

A fresh, separate Atlas environment (no data from Railway) running alongside ROS in AWS account
`780604660019`, region `ap-south-1`. Every Atlas resource is tagged `app=atlas`; ROS's resources are
untouched except for two host rules and one certificate added to its load balancer's HTTPS listener.

| | |
|---|---|
| Web | https://atlas.revora.dev → ECS service `atlas-web` (1 task, port 3000) |
| API | https://api.atlas.revora.dev → ECS service `atlas-api` (2 tasks, port 4000, health `/health`) |
| Worker | ECS service `atlas-worker` (1 task): `celery … worker -B` (background jobs + beat schedule) |
| Cluster | ECS `ros-production` (Fargate, ARM64), private subnets `subnet-052251d9fd2fea20f`, `subnet-030b754efd746b37b` (NAT egress) |
| Load balancer | ROS's `ros-production` ALB — HTTPS listener rules **100** (`api.atlas.revora.dev` → TG `atlas-production-api`) and **110** (`atlas.revora.dev` → TG `atlas-production-web`) |
| Database | RDS `atlas-production` — Postgres 16, db.t4g.medium, 20 GB gp3 encrypted, private, 7-day backups, deletion protection |
| Redis | ElastiCache `atlas-production` — cache.t4g.micro, single node |
| Files | S3 `atlas-production-files-780604660019` (private, SSE) — accessed via the task role (`S3_USE_IAM_ROLE=true`) |
| Secrets | Secrets Manager `atlas-production/app` (DATABASE_URL, REDIS_URL, SECRET_KEY, JWT_SECRET, JWT_REFRESH_SECRET), `atlas-production/db-password` |
| IAM | `atlas-production-ecs-execution` (pull, logs, read `atlas-production/*` secrets), `atlas-production-app` (S3 bucket only) |
| Security groups | `atlas-production-tasks` (from ALB only), `atlas-production-db` / `atlas-production-redis` (from tasks only) |
| Images | ECR `atlas-api`, `atlas-web`, tagged with the git short SHA |
| Logs | CloudWatch `/atlas/production` (30 days), stream prefixes `api/`, `web/`, `worker/`, `migrate/` |
| Certificate | ACM `atlas.revora.dev` + `api.atlas.revora.dev` (DNS-validated) |

## DNS (revora.dev is hosted outside this AWS account)

| Name | Type | Value |
|---|---|---|
| `_3e81cdf59394dc10228cc00ffd7ccfe7.atlas.revora.dev` | CNAME | `_99cc0b8d779cd94f2282cf0154b399e2.wzccmgtwzk.acm-validations.aws` |
| `_95f6fc471b582b4b03dd8cf0b766a394.api.atlas.revora.dev` | CNAME | `_32e258eb700ef42d65c74359582021dd.wzccmgtwzk.acm-validations.aws` |
| `atlas.revora.dev` | CNAME | `ros-production-1559903257.ap-south-1.elb.amazonaws.com` |
| `api.atlas.revora.dev` | CNAME | `ros-production-1559903257.ap-south-1.elb.amazonaws.com` |

Once the certificate is `ISSUED`, attach it to the listener (SNI):

```bash
aws elbv2 add-listener-certificates --region ap-south-1 \
  --listener-arn arn:aws:elasticloadbalancing:ap-south-1:780604660019:listener/app/ros-production/55192db6be1146bb/4da66e5e2ec5c92e \
  --certificates CertificateArn=arn:aws:acm:ap-south-1:780604660019:certificate/70789430-66d0-4e07-ad60-09570b76ddf1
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
- Not deployed here (still Railway-only): MCP server, hocuspocus collab editing, graph/parse services.
