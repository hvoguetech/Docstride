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
fi

ARGS=(-s -m "$TIMEOUT" -X POST "${URL%/}/event"
      -H "Content-Type: application/json"
      --data-binary "$INPUT" -o /dev/null)
[ -n "$TOKEN" ] && ARGS+=(-H "Authorization: Bearer $TOKEN")

curl "${ARGS[@]}" 2>/dev/null || true
exit 0
