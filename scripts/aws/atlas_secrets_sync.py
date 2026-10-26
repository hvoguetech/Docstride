#!/usr/bin/env python3
"""Fill the AWS secret `atlas-production/app` for the Atlas-on-AWS environment (docs/deploy-aws.md).

* Copies third-party credentials from the Railway `delightful-flow` production services (api,
  freestyle-svc) — the AWS environment uses the same external accounts.
* Generates fresh internal service-to-service tokens (never shared with Railway) — only if absent,
  so re-running is safe.
* Builds the litellm / OpenFGA database URLs from the RDS master password secret.

Prints key NAMES only, never values. Requires: `railway` CLI logged in, AWS credentials for account
780604660019. Run from the repo root:  python3 scripts/aws/atlas_secrets_sync.py
"""
import json
import secrets
import subprocess

REGION = "ap-south-1"
APP_SECRET = "atlas-production/app"
DB_PW_SECRET = "atlas-production/db-password"
RDS_HOST = "atlas-production.cy6tz2uvbgyk.ap-south-1.rds.amazonaws.com"

COPY_FROM_API = [
    "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "E2B_API_KEY", "FREESTYLE_API_KEY",
    "GITHUB_APP_CLIENT_ID", "GITHUB_APP_CLIENT_SECRET", "GITHUB_APP_ID", "GITHUB_APP_PRIVATE_KEY",
    "GITHUB_APP_WEBHOOK_SECRET", "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET",
    "NEON_API_KEY", "NEON_PROJECT_ID", "ONYX_API_KEY", "PREVIEW_SUPABASE_ANON_KEY",
    "ACTIVEPIECES_PROJECT_ID", "ACTIVEPIECES_SVC_EMAIL", "ACTIVEPIECES_SVC_PASSWORD",
]
COPY_FROM_FREESTYLE = ["FREESTYLE_SNAPSHOT_ID"]
GENERATE = ["PARSE_SVC_TOKEN", "GRAPH_SVC_TOKEN", "FREESTYLE_SERVICE_SECRET", "FGA_API_TOKEN", "LITELLM_SALT_KEY"]


def _run(*cmd: str) -> str:
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout


def _railway_vars(service: str) -> dict:
    return json.loads(_run("railway", "variables", "--service", service, "--json"))


def _secret(secret_id: str) -> str:
    return _run("aws", "secretsmanager", "get-secret-value", "--region", REGION, "--secret-id", secret_id,
                "--query", "SecretString", "--output", "text").strip()


def main() -> None:
    app = json.loads(_secret(APP_SECRET))
    api, fs = _railway_vars("api"), _railway_vars("freestyle-svc")

    copied = [k for k in COPY_FROM_API if api.get(k)]
    for k in copied:
        app[k] = api[k]
    for k in COPY_FROM_FREESTYLE:
        if fs.get(k):
            app[k] = fs[k]
            copied.append(k)

    generated = [k for k in GENERATE if k not in app]
    for k in generated:
        app[k] = secrets.token_urlsafe(32)
    if "LITELLM_MASTER_KEY" not in app:
        app["LITELLM_MASTER_KEY"] = "sk-" + secrets.token_urlsafe(32)
        generated.append("LITELLM_MASTER_KEY")

    pw = _secret(DB_PW_SECRET)
    app["LITELLM_DATABASE_URL"] = f"postgresql://atlas:{pw}@{RDS_HOST}:5432/litellm"
    app["OPENFGA_DATASTORE_URI"] = f"postgres://atlas:{pw}@{RDS_HOST}:5432/openfga?sslmode=require"

    subprocess.run(["aws", "secretsmanager", "put-secret-value", "--region", REGION, "--secret-id", APP_SECRET,
                    "--secret-string", json.dumps(app)], check=True, capture_output=True)

    missing = [k for k in COPY_FROM_API + COPY_FROM_FREESTYLE if k not in copied]
    print(f"copied from Railway ({len(copied)}): {', '.join(copied)}")
    print(f"missing on Railway ({len(missing)}): {', '.join(missing) or 'none'}")
    print(f"generated ({len(generated)}): {', '.join(generated) or 'none (already present)'}")
    print(f"{APP_SECRET} now holds {len(app)} keys")


if __name__ == "__main__":
    main()
