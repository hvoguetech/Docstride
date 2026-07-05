#!/usr/bin/env bash
# Deploy Railway services for this monorepo — the ONE correct way, per service.
#
# WHY THIS EXISTS
#   Railway here is NOT git-connected: deploys are manual `railway up` of the working
#   tree, and each service needs a DIFFERENT correct invocation. Getting it wrong fails
#   SILENTLY — Railway keeps the last-good build and `railway service list` /
#   latestDeployment.status can still read SUCCESS while the newest build actually FAILED.
#   (That masked ~3 failed `web` deploys on 2026-07-05; web served a stale build for a day.)
#   So this script (a) runs the right command per service, and (b) VERIFIES the new build
#   via `railway deployment list` — the only trustworthy status.
#
# USAGE
#   scripts/deploy.sh api                 # one service
#   scripts/deploy.sh api mcp worker      # several
#   scripts/deploy.sh all                 # all code services
#
# NOTE: deploys the current WORKING TREE (not a git commit). Commit first — concurrent
# sessions can dirty the tree, and whatever is on disk is what ships.

set -uo pipefail

PROJECT_ID="14f5d98c-5a24-4fd0-aa12-214359362ffd"
ENVIRONMENT="production"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

ALL_SERVICES=(api mcp worker web)

# Per-service `railway up` arguments.
#   api / mcp / worker  → build via Dockerfile from the repo root (rootDirectory pinned in
#                         their Railway service config; api also matches the root railway.toml).
#   web                 → THE EXCEPTION. Must upload ONLY apps/web (--path-as-root); otherwise
#                         Railway builds the repo root with Railpack (root railway.toml lists
#                         web as builder=railpack) and FAILS: "No start command detected".
#                         --path-as-root apps/web → apps/web/railway.json's DOCKERFILE is used.
up_args() {
  case "$1" in
    web)            echo "apps/web --path-as-root --service web" ;;
    api|mcp|worker) echo "--service $1" ;;
    *)              echo "__ERR__" ;;
  esac
}

deploy_one() {
  local svc="$1" args out dep status i
  args="$(up_args "$svc")"
  if [ "$args" = "__ERR__" ]; then echo "❌ unknown service: $svc"; return 1; fi

  echo "──────── deploying ${svc} ────────"
  # shellcheck disable=SC2086
  out="$(railway up $args --project "$PROJECT_ID" --environment "$ENVIRONMENT" --detach 2>&1)"
  if [ $? -ne 0 ]; then echo "$out"; echo "❌ ${svc}: upload failed"; return 1; fi
  echo "$out" | grep -iE 'build logs|indexing|uploading' | tail -2

  dep="$(printf '%s' "$out" | grep -oE 'id=[0-9a-f-]{36}' | head -1 | cut -d= -f2)"
  if [ -z "$dep" ]; then echo "⚠️  ${svc}: could not parse deployment id — verify manually"; return 1; fi
  echo "${svc}: deployment ${dep} — polling build status…"

  for i in $(seq 1 60); do        # up to ~10 min
    sleep 10
    status="$(railway deployment list --service "$svc" 2>/dev/null \
              | grep "$dep" | grep -oE 'SUCCESS|FAILED|CRASHED|REMOVED|BUILDING|DEPLOYING|INITIALIZING|QUEUED' | head -1)"
    case "$status" in
      SUCCESS)                 echo "✅ ${svc}: ${dep} SUCCESS"; return 0 ;;
      FAILED|CRASHED|REMOVED)  echo "❌ ${svc}: ${dep} ${status} — inspect: railway logs --service ${svc} --build ${dep}"; return 1 ;;
      *)                       printf '   %s: %s… (%ds)\n' "$svc" "${status:-pending}" "$((i*10))" ;;
    esac
  done
  echo "⏱️  ${svc}: ${dep} still building after 10m — check manually"; return 1
}

# ── main ──────────────────────────────────────────────────────────────────────
if [ $# -eq 0 ]; then
  echo "usage: scripts/deploy.sh <api|mcp|worker|web|all> [more services…]"; exit 2
fi

if [ -n "$(git status --porcelain 2>/dev/null)" ]; then
  echo "⚠️  working tree is DIRTY — railway up ships the working tree, not a commit."
  echo "    Uncommitted (incl. concurrent-session) changes WILL deploy. Ctrl-C within 4s to abort."
  sleep 4
fi

services=()
for a in "$@"; do
  if [ "$a" = "all" ]; then services=("${ALL_SERVICES[@]}"); else services+=("$a"); fi
done

rc=0
declare -a results=()
for s in "${services[@]}"; do
  if deploy_one "$s"; then results+=("$s: OK"); else results+=("$s: FAILED"); rc=1; fi
done

echo "════════ summary ════════"
for r in "${results[@]}"; do echo "  $r"; done
exit $rc
