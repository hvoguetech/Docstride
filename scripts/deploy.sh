#!/usr/bin/env bash
# Deploy Railway services for this monorepo — the ONE correct way, per service.
#
# HARD-WON RULES (each cost real prod pain — do not "simplify" these away):
#   1. Railway here is NOT git-connected; deploys are manual `railway up`.
#   2. DEPLOY FROM A DETACHED WORKTREE, never the main repo dir. Running
#      `railway up --service <svc>` from the linked main dir STRIPS that service's
#      `rootDirectory` in Railway → its build falls back to Railpack on the repo root →
#      "No start command detected" → deploy FAILS, and the service stays broken for
#      every future deploy until rootDirectory is restored (see docs at bottom).
#   3. api/worker/web ALL build via their own apps/<svc>/Dockerfile from a repo-root
#      upload — their service `rootDirectory` (/apps/<svc>) points Railway at the right dir.
#      (web used to be Railpack-special with `--path-as-root`; it now has its own Dockerfile,
#      so it deploys like the rest — do NOT re-add --path-as-root for web, it breaks the
#      build. Only freestyle-svc, which has no rootDirectory, still uploads --path-as-root.)
#   4. Failed builds are SILENT — Railway keeps the last-good deploy and the status
#      surface can still read SUCCESS. So we VERIFY every build via
#      `railway deployment list` (the only trustworthy status).
#
# USAGE
#   scripts/deploy.sh api worker web         # specific services
#   scripts/deploy.sh all                    # all code services
#   REF=<git-ref> scripts/deploy.sh api      # deploy a specific commit (default: HEAD)
#
# Always deploys a COMMITTED ref from a clean worktree — never the dirty working tree,
# so concurrent-session changes never leak. Commit first if you want new code shipped.

set -uo pipefail
PROJECT_ID="14f5d98c-5a24-4fd0-aa12-214359362ffd"
ENVIRONMENT="${ENVIRONMENT:-production}"   # override: ENVIRONMENT=qa scripts/deploy.sh api
REF="${REF:-HEAD}"
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# No separate mcp service: the api serves the MCP endpoint at /mcp (apps/api/app/mcp_server.py).
ALL_SERVICES=(api worker web)
# The ONLY ref `web` may ship to PRODUCTION — enforced by the mainline guard in main (every prod-web
# clobber this session came from deploying a stale/feature worktree). Override branch with MAINLINE=…,
# bypass entirely with ALLOW_NONMAINLINE=1.
MAINLINE="${MAINLINE:-context-supply-chain-and-ui-fixes}"
ALLOW_NONMAINLINE="${ALLOW_NONMAINLINE:-0}"

WT=""
cleanup() { [ -n "$WT" ] && git -C "$REPO" worktree remove "$WT" --force >/dev/null 2>&1 || true; }
trap cleanup EXIT

up_args() {   # `railway up` args, run from INSIDE the worktree
  case "$1" in
    # web + freestyle-svc ship their OWN Dockerfile + a pinned rootDirectory (/apps/web,
    # /freestyle-svc) — so they build from a repo-root upload exactly like api/mcp/worker (Railway
    # descends into rootDirectory and builds the Dockerfile there). A --path-as-root upload would
    # make Railway look for that subdir INSIDE the already-scoped snapshot → "lstat …/snapshot-
    # target-unpack/<dir>: no such file" build failure (web 2026-07-21; freestyle-svc 2026-07-28).
    # Do NOT re-add --path-as-root for these.
    api|worker|web|freestyle-svc) echo "--service $1" ;;
    # litellm-proxy (atlas #490): own apps/litellm-proxy/Dockerfile + pinned rootDirectory, builds
    # from a repo-root upload like api/web. Not in ALL_SERVICES (infra, deploy explicitly).
    litellm-proxy)      echo "--service $1" ;;
    # hocuspocus (atlas #602): real-time collab websocket svc; own /hocuspocus Dockerfile + pinned
    # rootDirectory, builds from a repo-root upload like the rest. Not in ALL_SERVICES (deploy explicitly).
    hocuspocus)         echo "--service $1" ;;
    # graph-svc (atlas #625/#626): Atlas-owned graph substrate; own apps/graph-svc Dockerfile + pinned
    # rootDirectory. Not in ALL_SERVICES (deploy explicitly).
    graph-svc)          echo "--service $1" ;;
    # parse-svc (atlas #648): Docling document parsing; own apps/parse-svc Dockerfile + pinned
    # rootDirectory. Not in ALL_SERVICES (deploy explicitly).
    parse-svc)          echo "--service $1" ;;
    *)                  echo "__ERR__" ;;
  esac
}

verify() {    # <svc> <deployId> → 0 iff SUCCESS
  local svc="$1" dep="$2" i status
  for i in $(seq 1 60); do          # up to ~10 min
    sleep 10
    status="$(railway deployment list --service "$svc" --environment "$ENVIRONMENT" 2>/dev/null | grep "$dep" \
              | grep -oE 'SUCCESS|FAILED|CRASHED|REMOVED|BUILDING|DEPLOYING|INITIALIZING|QUEUED' | head -1)"
    case "$status" in
      SUCCESS)                echo "✅ $svc: $dep SUCCESS"; return 0 ;;
      FAILED|CRASHED|REMOVED) echo "❌ $svc: $dep $status — inspect: railway logs --service $svc --build $dep"; return 1 ;;
      *)                      printf '   %s: %s… (%ds)\n' "$svc" "${status:-pending}" "$((i*10))" ;;
    esac
  done
  echo "⏱️  $svc: $dep still building after 10m — check manually"; return 1
}

# Post-deploy readiness probe. A build/verify SUCCESS only means the container came UP — it does NOT
# catch a runtime failure that fires on real requests (e.g. the 2026-08-14 ChangeEvent mapper-init
# outage: every DB query 500'd while /health stayed 200 and the deploy read SUCCESS). So we hit the
# DB-backed /health/ready and FAIL the deploy on a 5xx. api only (it owns the DB + that endpoint).
# The api's public Railway domain (matches web's NEXT_PUBLIC_API_URL). The old api.revora.dev default
# was dead — the probe silently returned "inconclusive" every deploy, disabling this safeguard. If a
# custom api domain is added later, override via SMOKE_URL=… or update this default.
SMOKE_URL="${SMOKE_URL:-https://api-production-55536.up.railway.app}"
smoke() {
  local svc="$1" code
  [ "$svc" = "api" ] || return 0
  for i in $(seq 1 12); do          # up to ~60s for the new deploy to start serving
    sleep 5
    # curl writes "000" to stdout on a connection failure (and exits non-zero, which we ignore) — so
    # capture just the code; don't append another 000 with `|| echo`, which broke the retry match.
    code="$(curl -s -o /dev/null -m 10 -w '%{http_code}' "$SMOKE_URL/health/ready" 2>/dev/null)"; code="${code:-000}"
    case "$code" in
      2*)  echo "🩺 api: readiness OK ($code)"; return 0 ;;
      5*)  echo "🚑 api: readiness FAILED — $SMOKE_URL/health/ready returned $code (live but UNHEALTHY)"; return 1 ;;
      000) printf '   api: readiness — no response yet (%ds)\n' "$((i*5))" ;;
      *)   echo "🩺 api: readiness $code (non-5xx) — app is up"; return 0 ;;
    esac
  done
  # A probe that never connects (e.g. restricted network / no public egress) must NOT fail an
  # otherwise-good deploy — only an actual 5xx does.
  echo "⚠️  api: readiness inconclusive (no response from $SMOKE_URL/health/ready) — verify manually"
  return 0
}

deploy_one() {
  local svc="$1" args out dep
  args="$(up_args "$svc")"
  [ "$args" = "__ERR__" ] && { echo "❌ unknown service: $svc"; return 1; }
  echo "──────── deploying $svc ────────"
  # shellcheck disable=SC2086
  out="$(cd "$WT" && railway up $args --project "$PROJECT_ID" --environment "$ENVIRONMENT" --detach 2>&1)" \
    || { echo "$out"; echo "❌ $svc: upload failed"; return 1; }
  echo "$out" | grep -iE 'build logs' | tail -1
  dep="$(printf '%s' "$out" | grep -oE 'id=[0-9a-f-]{36}' | head -1 | cut -d= -f2)"
  [ -z "$dep" ] && { echo "⚠️  $svc: could not parse deployment id — verify manually"; return 1; }
  echo "$svc: deployment $dep"
  verify "$svc" "$dep" || return 1
  smoke "$svc"
}

# ── main ──────────────────────────────────────────────────────────────────────
[ $# -eq 0 ] && { echo "usage: [REF=<ref>] scripts/deploy.sh <api|worker|web|all>…"; exit 2; }
services=(); for a in "$@"; do [ "$a" = "all" ] && services=("${ALL_SERVICES[@]}") || services+=("$a"); done

# ── Mainline guard ──────────────────────────────────────────────────────────────
# Deploying `web` to production from a feature/stale worktree clobbered prod repeatedly. So: a
# prod `web` deploy must ship origin/$MAINLINE's tip — nothing else. Land your change on $MAINLINE
# and push first, then `REF=origin/$MAINLINE scripts/deploy.sh web`. Bypass with ALLOW_NONMAINLINE=1.
if [ "$ENVIRONMENT" = "production" ] && [ "$ALLOW_NONMAINLINE" != "1" ]; then
  for s in "${services[@]}"; do
    [ "$s" = "web" ] || continue
    git -C "$REPO" fetch origin "$MAINLINE" --quiet 2>/dev/null || true
    reftip="$(git -C "$REPO" rev-parse --verify --quiet "$REF^{commit}" 2>/dev/null || true)"
    mltip="$(git -C "$REPO" rev-parse --verify --quiet "origin/$MAINLINE^{commit}" 2>/dev/null || true)"
    if [ -z "$mltip" ]; then
      echo "⚠️  mainline guard: cannot resolve origin/$MAINLINE — proceeding without it"
    elif [ "$reftip" != "$mltip" ]; then
      echo "❌ refusing to deploy 'web' to production from '$REF' ($(git -C "$REPO" rev-parse --short "$REF" 2>/dev/null || echo '?'))."
      echo "   Prod web must ship origin/$MAINLINE ($(git -C "$REPO" rev-parse --short "$mltip"))."
      echo "   → land it on $MAINLINE and push, then:  REF=origin/$MAINLINE scripts/deploy.sh web"
      echo "   → deliberate exception:                 ALLOW_NONMAINLINE=1 scripts/deploy.sh web"
      exit 1
    fi
    break
  done
fi

WT="$(mktemp -d)"; rmdir "$WT"          # unique path; git worktree add re-creates it
git -C "$REPO" worktree add --detach "$WT" "$REF" >/dev/null 2>&1 \
  || { echo "❌ cannot create worktree at ref '$REF'"; WT=""; exit 1; }
echo "deploying ref '$REF' ($(git -C "$WT" rev-parse --short HEAD)) from a clean worktree"

rc=0; declare -a results=()
for s in "${services[@]}"; do
  if deploy_one "$s"; then results+=("$s: OK"); else results+=("$s: FAILED"); rc=1; fi
done
echo "════════ summary ════════"; for r in "${results[@]}"; do echo "  $r"; done
exit $rc

# ── If a service gets poisoned to Railpack (build shows "using build driver railpack"
#    then "No start command detected"), its rootDirectory was stripped. Restore it:
#      railway environment edit --json <<'JSON'
#      {"services":{"<serviceId>":{"source":{"rootDirectory":"/apps/<svc>"}}}}
#      JSON
#    Verify with: railway environment config --json  (check services.<id>.source)
#    Service IDs: api=0b5c806c-87b8-42a6-8261-db1214ca8c11  worker=fd978c91-e102-49a5-a473-d77bbcce2450
#                 mcp=279f429e-ff5d-473d-87da-1d5b301adbee  web=361ec3b8-e833-4384-9df8-def6344c6233
