#!/usr/bin/env bash
# Replicate a new Railway environment from production — one command.
#
# Forks the source environment (which gives the new env its OWN Postgres / Redis / Bucket, with
# the DB/Redis/S3 reference vars auto-rewired), then fixes the HARDCODED url literals the fork
# copies verbatim (FRONTEND_BASE_URL, CORS, OAuth redirect, NEXT_PUBLIC_API_URL) to point at the
# new env's own domains, and deploys the 4 code services. This is exactly how the `qa` env was
# stood up (see the qa-environment memory) — now scripted.
#
# Usage:
#   scripts/new-environment.sh <env-name> [--seed] [--from <source-env>]
#     --seed        set SEED_DEMO_DATA=true on api → a loginable demo account
#                   (alice@example.com / password123). Google OAuth won't work in a fork
#                   without its own console redirect, so seeding is the way in.
#     --from <env>  environment to duplicate (default: production)
#
# Requires: railway CLI (logged in) + jq. Idempotent-ish: skips the fork if the env exists.
set -uo pipefail

PROJECT_ID="14f5d98c-5a24-4fd0-aa12-214359362ffd"
SRC="production"
SEED=0
ENVNAME=""

while [ $# -gt 0 ]; do
  case "$1" in
    --seed)    SEED=1; shift ;;
    --from)    SRC="${2:?}"; shift 2 ;;
    -h|--help) grep '^#' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    -*)        echo "unknown arg: $1" >&2; exit 2 ;;
    *)         ENVNAME="$1"; shift ;;
  esac
done
[ -n "$ENVNAME" ] || { echo "usage: scripts/new-environment.sh <env-name> [--seed] [--from <src>]" >&2; exit 2; }

command -v railway >/dev/null 2>&1 || { echo "error: railway CLI not found" >&2; exit 2; }
command -v jq      >/dev/null 2>&1 || { echo "error: jq not found (brew install jq)" >&2; exit 2; }

REPO="$(cd "$(dirname "$0")/.." && pwd)"
dom() { railway variables --service "$1" --environment "$ENVNAME" --json 2>/dev/null | jq -r '.RAILWAY_PUBLIC_DOMAIN // empty'; }

# ── 1) Fork the environment (services + config + its own Postgres/Redis/Bucket) ──
if railway environment list 2>/dev/null | grep -qw "$ENVNAME"; then
  echo "• environment '$ENVNAME' already exists — skipping fork"
else
  echo "→ forking '$SRC' → '$ENVNAME' (provisions its own Postgres/Redis/Bucket)…"
  railway environment new "$ENVNAME" --duplicate "$SRC" >/dev/null \
    || { echo "❌ fork failed" >&2; exit 1; }
fi

# ── 2) Read the new env's auto-generated public domains ──────────────────────────
sleep 3
WEB_DOM="$(dom web)"; API_DOM="$(dom api)"
[ -n "$WEB_DOM" ] && [ -n "$API_DOM" ] || { echo "❌ couldn't read web/api domains for '$ENVNAME'" >&2; exit 1; }
WEB="https://$WEB_DOM"; API="https://$API_DOM"
echo "  web=$WEB"
echo "  api=$API"

# ── 3) Rewire the HARDCODED url literals to this env's own domains ───────────────
# The fork copies prod's verbatim (e.g. FRONTEND_BASE_URL still points at prod), so they MUST be
# rewritten or the new env talks to prod. DB/Redis/S3 are references and self-isolate on fork.
echo "→ rewiring url vars…"
railway variables --service api --environment "$ENVNAME" --skip-deploys \
  --set "FRONTEND_BASE_URL=$WEB" \
  --set "BACKEND_CORS_ORIGINS=[\"$WEB\"]" \
  --set "GOOGLE_OAUTH_REDIRECT_URI=$API/api/v1/auth/google/callback" >/dev/null
railway variables --service worker --environment "$ENVNAME" --skip-deploys \
  --set "FRONTEND_BASE_URL=$WEB" >/dev/null
railway variables --service web --environment "$ENVNAME" --skip-deploys \
  --set "NEXT_PUBLIC_API_URL=$API" >/dev/null
if [ "$SEED" = "1" ]; then
  railway variables --service api --environment "$ENVNAME" --skip-deploys --set "SEED_DEMO_DATA=true" >/dev/null
  echo "  SEED_DEMO_DATA=true (demo login enabled)"
fi

# ── 4) Deploy the 4 code services (api first: its pre-deploy builds the schema on the fresh DB) ─
echo "→ deploying code services to '$ENVNAME'…"
ENVIRONMENT="$ENVNAME" "$REPO/scripts/deploy.sh" api web mcp worker

echo ""
echo "✅ environment '$ENVNAME' is up (isolated from $SRC — own Postgres/Redis/Bucket):"
echo "   web: $WEB"
echo "   api: $API"
[ "$SEED" = "1" ] && echo "   login: alice@example.com / password123 (seeded demo account)"
echo "   note: Google OAuth needs its own Google-console redirect URI ($API/api/v1/auth/google/callback)"
echo "         if you want SSO in this env; otherwise use the seeded login."
