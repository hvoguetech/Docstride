#!/usr/bin/env bash
# Agent telemetry capture hook (nhi.3 / nhi.14).
#
# INERT BY DEFAULT: does nothing unless CLAUDE_TRACE_URL is set. Safe to live in
# .claude/settings.json — capture only turns on when the env vars are exported.
#
# Reads the Claude Code hook JSON from stdin and forwards it to the trace ingest
# endpoint. On Stop / SessionEnd it ALSO uploads the transcript body, so a cloud
# API (which does not share a filesystem with the developer's machine) can
# backfill the full-fidelity timeline. Always exits 0 — never blocks a tool call.
set -u

URL="${CLAUDE_TRACE_URL:-}"
[ -z "$URL" ] && exit 0   # disabled — no env, no-op

INPUT="$(cat)"
TOKEN="${CLAUDE_TRACE_TOKEN:-}"
TIMEOUT=3

# Attach the transcript body on end-of-turn/session (cloud upload path).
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

  # Owner/repo for repo linkage. Prefer explicit env, else read the ros MCP headers
  # (X-GPM-Owner / X-GPM-Repo) from .mcp.json — the project already declares them there,
  # so no extra CLAUDE_TRACE_* env vars are needed for repo attribution.
  OWNER="${CLAUDE_TRACE_OWNER:-}"
  REPO="${CLAUDE_TRACE_REPO:-}"
  MCP_JSON="${CLAUDE_PROJECT_DIR:-.}/.mcp.json"
  if { [ -z "$OWNER" ] || [ -z "$REPO" ]; } && [ -f "$MCP_JSON" ]; then
    [ -z "$OWNER" ] && OWNER="$(jq -r '.mcpServers.ros.headers["X-GPM-Owner"] // empty' "$MCP_JSON" 2>/dev/null)"
    [ -z "$REPO" ]  && REPO="$(jq -r '.mcpServers.ros.headers["X-GPM-Repo"] // empty' "$MCP_JSON" 2>/dev/null)"
  fi

  # Self-report the claimed task (if the session exported it) so every event links to
  # its task at ingest — no separate /agent/claim-issue call required.
  ENR="$(printf '%s' "$INPUT" | jq \
    --arg owner "$OWNER" \
    --arg repo  "$REPO" \
    --arg issue "${CLAUDE_TRACE_ISSUE:-}" \
    --arg bead  "${CLAUDE_TRACE_BEAD:-}" \
    '. + (if $owner != "" then {owner:$owner} else {} end)
       + (if $repo  != "" then {repo:$repo}   else {} end)
       + (if $issue != "" then {issue_number:($issue|tonumber? // empty)} else {} end)
       + (if $bead  != "" then {bead_ref:$bead} else {} end)' 2>/dev/null)"
  [ -n "$ENR" ] && INPUT="$ENR"
fi

ARGS=(-s -m "$TIMEOUT" -X POST "${URL%/}/event"
      -H "Content-Type: application/json"
      --data-binary "$INPUT" -o /dev/null)
# CLAUDE_TRACE_TOKEN is an agent API key (gpc_…) — sent as X-API-Key, the header the
# API validates keys on. (The API also accepts it as a bearer token as of the auth
# hardening, but X-API-Key is the canonical path and needs no server change.)
[ -n "$TOKEN" ] && ARGS+=(-H "X-API-Key: $TOKEN")

curl "${ARGS[@]}" 2>/dev/null || true
exit 0
