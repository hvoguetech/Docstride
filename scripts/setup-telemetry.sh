#!/usr/bin/env bash
# Set up RamanOS agent telemetry capture in a project — a one-command installer.
# It (1) installs the capture hook (.claude/hooks/telemetry.sh), (2) wires it into
# .claude/settings.json for every session lifecycle event (idempotent — existing hooks
# like `bd prime` are preserved), and (3) writes .claude/telemetry.env with your endpoint
# + agent key. The hook is INERT until that env is sourced, so it's safe to commit.
#
# The token must be a dedicated AGENT API key (gpc_…) — create one from the workspace
# Team page ("Create agent"), so runs are attributed to the agent and show up in Fleet.
#
# Usage:
#   scripts/setup-telemetry.sh --token gpc_XXXX                 # → production
#   scripts/setup-telemetry.sh --token gpc_XXXX --local          # → localhost:4000
#   scripts/setup-telemetry.sh --token gpc_XXXX --url https://…/api/v1/telemetry
#   scripts/setup-telemetry.sh --token gpc_XXXX --test           # also smoke-test auth
#
# After it runs, activate capture in the shell that launches Claude Code:
#   source .claude/telemetry.env && claude
set -euo pipefail

PROD_URL="https://api-production-55536.up.railway.app/api/v1/telemetry"
LOCAL_URL="http://localhost:4000/api/v1/telemetry"

URL="$PROD_URL"
TOKEN=""
DO_TEST=0

while [ $# -gt 0 ]; do
  case "$1" in
    --token) TOKEN="${2:-}"; shift 2 ;;
    --url)   URL="${2:-}"; shift 2 ;;
    --local) URL="$LOCAL_URL"; shift ;;
    --test)  DO_TEST=1; shift ;;
    -h|--help) grep '^#' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Unknown arg: $1" >&2; exit 2 ;;
  esac
done

# Resolve repo root (this script lives in scripts/).
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CLAUDE_DIR="$ROOT/.claude"
HOOK="$CLAUDE_DIR/hooks/telemetry.sh"
SETTINGS="$CLAUDE_DIR/settings.json"
ENV_FILE="$CLAUDE_DIR/telemetry.env"

if [ -z "$TOKEN" ]; then
  echo "error: --token gpc_… is required (create one from the Team page → Create agent)." >&2
  exit 2
fi
case "$TOKEN" in
  gpc_*) : ;;
  *) echo "warning: token does not start with 'gpc_' — is this an agent API key?" >&2 ;;
esac

# ── 1. Install the capture hook (only if absent — non-destructive) ─────────────
mkdir -p "$CLAUDE_DIR/hooks"
if [ -f "$HOOK" ]; then
  echo "• hook already present: $HOOK (left as-is)"
else
  cat > "$HOOK" <<'HOOK'
#!/usr/bin/env bash
# Agent telemetry capture hook. INERT BY DEFAULT: does nothing unless CLAUDE_TRACE_URL is
# set, so it's safe to commit. Reads the Claude Code hook JSON from stdin and forwards it to
# the trace ingest endpoint; on Stop/SessionEnd also uploads the transcript body. Exits 0.
set -u
URL="${CLAUDE_TRACE_URL:-}"
[ -z "$URL" ] && exit 0
INPUT="$(cat)"
TOKEN="${CLAUDE_TRACE_TOKEN:-}"
TIMEOUT=3
if command -v jq >/dev/null 2>&1; then
  EVENT="$(printf '%s' "$INPUT" | jq -r '.hook_event_name // empty' 2>/dev/null)"
  case "$EVENT" in
    SessionEnd|Stop|SubagentStop)
      TX="$(printf '%s' "$INPUT" | jq -r '.transcript_path // empty' 2>/dev/null)"
      if [ -n "$TX" ] && [ -f "$TX" ]; then
        ENRICHED="$(printf '%s' "$INPUT" | jq --rawfile tx "$TX" '. + {transcript_text:$tx}' 2>/dev/null)"
        [ -n "$ENRICHED" ] && { INPUT="$ENRICHED"; TIMEOUT=15; }
      fi
      ;;
  esac
  # Repo linkage: prefer explicit env, else read the ros MCP headers from .mcp.json.
  OWNER="${CLAUDE_TRACE_OWNER:-}"
  REPO="${CLAUDE_TRACE_REPO:-}"
  MCP_JSON="${CLAUDE_PROJECT_DIR:-.}/.mcp.json"
  if { [ -z "$OWNER" ] || [ -z "$REPO" ]; } && [ -f "$MCP_JSON" ]; then
    [ -z "$OWNER" ] && OWNER="$(jq -r '.mcpServers.ros.headers["X-GPM-Owner"] // empty' "$MCP_JSON" 2>/dev/null)"
    [ -z "$REPO" ]  && REPO="$(jq -r '.mcpServers.ros.headers["X-GPM-Repo"] // empty' "$MCP_JSON" 2>/dev/null)"
  fi
  ENR="$(printf '%s' "$INPUT" | jq \
    --arg owner "$OWNER" --arg repo "$REPO" \
    --arg issue "${CLAUDE_TRACE_ISSUE:-}" --arg bead "${CLAUDE_TRACE_BEAD:-}" \
    '. + (if $owner != "" then {owner:$owner} else {} end)
       + (if $repo  != "" then {repo:$repo}   else {} end)
       + (if $issue != "" then {issue_number:($issue|tonumber? // empty)} else {} end)
       + (if $bead  != "" then {bead_ref:$bead} else {} end)' 2>/dev/null)"
  [ -n "$ENR" ] && INPUT="$ENR"
fi
ARGS=(-s -m "$TIMEOUT" -X POST "${URL%/}/event" -H "Content-Type: application/json" --data-binary "$INPUT" -o /dev/null)
[ -n "$TOKEN" ] && ARGS+=(-H "X-API-Key: $TOKEN")
curl "${ARGS[@]}" 2>/dev/null || true
exit 0
HOOK
  chmod +x "$HOOK"
  echo "✓ installed hook: $HOOK"
fi

# ── 2. Wire the hook into settings.json for every lifecycle event (idempotent) ─
python3 - "$SETTINGS" <<'PY'
import json, os, sys
path = sys.argv[1]
cmd = "${CLAUDE_PROJECT_DIR}/.claude/hooks/telemetry.sh"
events = {"SessionStart": 5, "UserPromptSubmit": 5, "PostToolUse": 5,
          "Stop": 5, "SubagentStop": 5, "SessionEnd": 10}
try:
    with open(path) as f: cfg = json.load(f)
except Exception:
    cfg = {}
hooks = cfg.setdefault("hooks", {})
changed = False
for ev, timeout in events.items():
    groups = hooks.setdefault(ev, [])
    # already wired? (any group whose hook command mentions telemetry.sh)
    if any("telemetry.sh" in h.get("command", "")
           for g in groups for h in g.get("hooks", [])):
        continue
    entry = {"command": cmd, "type": "command", "timeout": timeout}
    if groups and isinstance(groups[0], dict):
        groups[0].setdefault("hooks", []).append(entry)
    else:
        groups.append({"matcher": "", "hooks": [entry]})
    changed = True
if changed or not os.path.exists(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(cfg, f, indent=2); f.write("\n")
    print(f"✓ wired telemetry hook into {path}")
else:
    print(f"• settings.json already wired: {path}")
PY

# ── 3. Write the env (endpoint + agent key) ────────────────────────────────────
cat > "$ENV_FILE" <<EOF
# Agent telemetry capture — generated by scripts/setup-telemetry.sh
# Gitignored (carries a secret). Source this to turn capture on:
#   source .claude/telemetry.env
export CLAUDE_TRACE_URL="$URL"
export CLAUDE_TRACE_TOKEN="$TOKEN"
EOF
chmod 600 "$ENV_FILE"
echo "✓ wrote $ENV_FILE"
echo "  CLAUDE_TRACE_URL=$URL"
echo "  CLAUDE_TRACE_TOKEN=gpc_…${TOKEN: -4}"

if [ "$DO_TEST" = "1" ]; then
  echo ""
  echo "→ smoke-testing auth against ${URL%/}/event …"
  payload='{"hook_event_name":"SessionStart","session_id":"telemetry-setup-smoketest"}'
  code="$(curl -s -m 10 -o /dev/null -w '%{http_code}' \
    -X POST "${URL%/}/event" -H "Content-Type: application/json" \
    -H "X-API-Key: $TOKEN" --data-binary "$payload")"
  if [ "$code" = "401" ] || [ "$code" = "403" ]; then
    echo "✗ auth rejected (HTTP $code) — check the token." >&2; exit 1
  elif [ "${code:0:1}" = "2" ]; then
    echo "✓ auth OK (HTTP $code) — a smoke-test run was opened."
  else
    echo "? unexpected HTTP $code — inspect the API." >&2
  fi
fi

echo ""
echo "Next: run  source .claude/telemetry.env  in the shell that launches Claude Code."
echo "Skills: install the built-in set from Workspace → Skills → 'Install must-have skills'"
echo "        (agents hydrate them automatically; locally, pull one with the get_skill MCP tool)."
