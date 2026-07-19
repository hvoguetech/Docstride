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
#   3. `web` is special: it must upload ONLY apps/web (`--path-as-root`). A repo-root
#      upload builds web with Railpack and fails. api/mcp/worker build via Dockerfile
#      from the repo root (their service `rootDirectory` points Railway at apps/<svc>).
#   4. Failed builds are SILENT — Railway keeps the last-good deploy and the status
#      surface can still read SUCCESS. So we VERIFY every build via
#      `railway deployment list` (the only trustworthy status).
#
# USAGE
#   scripts/deploy.sh api mcp worker web     # specific services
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
ALL_SERVICES=(api mcp worker web)

WT=""
cleanup() { [ -n "$WT" ] && git -C "$REPO" worktree remove "$WT" --force >/dev/null 2>&1 || true; }
trap cleanup EXIT

up_args() {   # `railway up` args, run from INSIDE the worktree
  case "$1" in
    web)            echo "apps/web --path-as-root --service web" ;;
    # freestyle-svc has no rootDirectory set (source {}) — like web, upload ONLY its own dir.
    freestyle-svc)  echo "freestyle-svc --path-as-root --service freestyle-svc" ;;
    api|mcp|worker) echo "--service $1" ;;
    *)              echo "__ERR__" ;;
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
  verify "$svc" "$dep"
}

# ── main ──────────────────────────────────────────────────────────────────────
[ $# -eq 0 ] && { echo "usage: [REF=<ref>] scripts/deploy.sh <api|mcp|worker|web|all>…"; exit 2; }
services=(); for a in "$@"; do [ "$a" = "all" ] && services=("${ALL_SERVICES[@]}") || services+=("$a"); done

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
