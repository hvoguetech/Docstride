# Agent Telemetry Capture — Hook Install Guide (nhi.3)

This wires Claude Code's hooks to stream agent **runs** and **tool-call timelines**
into Postgres (large payloads offloaded to MinIO), correlated to the bead/issue an
agent is working.

## What's already in place

- **Ingest API** — `POST /api/v1/telemetry/event` (`apps/api/app/api/telemetry.py`).
  Dispatches by `hook_event_name`; writes `AgentRun` + `AgentTraceEvent` rows.
- **Wrapper script** — `.claude/hooks/telemetry.sh`. Reads the hook JSON from stdin
  and forwards it to the ingest API. **Inert unless `CLAUDE_TRACE_URL` is set** and
  always exits 0, so it can never block or slow a tool call.
- **Run lifecycle** — runs open/bind at `/agent/claim-issue` (nhi.2); these hooks add
  the per-step event timeline.

## Activation (you do this deliberately)

### 1. Add the hooks block to `.claude/settings.json`

Merge the following into `.claude/settings.json` (keep the existing `bd prime`
`SessionStart` hook — both entries stay in the `SessionStart` array). Use
`settings.local.json` instead if you want it only for yourself, not the team.

```json
{
  "hooks": {
    "SessionStart": [
      {
        "matcher": "",
        "hooks": [
          { "command": "bd prime --hook-json", "type": "command" },
          { "command": "${CLAUDE_PROJECT_DIR}/.claude/hooks/telemetry.sh", "type": "command", "timeout": 5 }
        ]
      }
    ],
    "PostToolUse": [
      { "matcher": "", "hooks": [ { "command": "${CLAUDE_PROJECT_DIR}/.claude/hooks/telemetry.sh", "type": "command", "timeout": 5 } ] }
    ],
    "Stop": [
      { "hooks": [ { "command": "${CLAUDE_PROJECT_DIR}/.claude/hooks/telemetry.sh", "type": "command", "timeout": 5 } ] }
    ],
    "SubagentStop": [
      { "matcher": "", "hooks": [ { "command": "${CLAUDE_PROJECT_DIR}/.claude/hooks/telemetry.sh", "type": "command", "timeout": 5 } ] }
    ],
    "SessionEnd": [
      { "matcher": "", "hooks": [ { "command": "${CLAUDE_PROJECT_DIR}/.claude/hooks/telemetry.sh", "type": "command", "timeout": 10 } ] }
    ]
  }
}
```

### 2. Export the env vars (turns capture ON)

```bash
export CLAUDE_TRACE_URL="http://localhost:4000/api/v1/telemetry"
export CLAUDE_TRACE_TOKEN="<an agent API key>"   # generate from the Agent page
```

Until `CLAUDE_TRACE_URL` is set, the wrapper does nothing — so step 1 is safe to
commit without forcing capture on the whole team. Each developer opts in by setting
the env (or you add an `"env"` block to settings).

### 3. Make sure the API is running

`docker-compose up` (or your dev server) so `localhost:4000` answers. With
`STORAGE_DRIVER=local` (default) large tool outputs land under `LOCAL_STORAGE_PATH`;
set `STORAGE_DRIVER=minio` for the S3 path.

## What each hook captures

| Hook | Ingest behaviour |
|------|------------------|
| `SessionStart` | opens an `AgentRun` (idempotent per `session_id`) |
| `PostToolUse` | one `AgentTraceEvent` (type `tool_use`): `tool_input` → `payload`, result → preview inline + full text to MinIO via `blob_key`, `is_error` from exit code / `*Failure` |
| `UserPromptSubmit` | a `message`/`user` event |
| `Stop` / `SubagentStop` | records `transcript_path` on the run for full-fidelity backfill |
| `SessionEnd` | closes the run; stores `transcript_path` |

`PreToolUse` is intentionally skipped (PostToolUse already carries input + result).

## Correlation to beads

Events correlate to a run by **`session_id`**. When an agent claims an issue via
`POST /agent/claim-issue` it passes the same `session_id`, so the run opened there
(bound to the bead) is the run these tool events attach to. No separate claim-parsing
is required, though PostToolUse on `Bash(bd ... --claim)` is available as a fallback
signal.

## Cloud vs local (transcript upload)

The product runs centrally; agents run on developer machines, so the API does **not**
share a filesystem with the agent. On `Stop`/`SessionEnd` the wrapper therefore
**uploads the transcript body** (`transcript_text`, attached via `jq --rawfile`) — the
server ingests the content directly, no path needed. If `jq` or the file is missing it
falls back to sending `transcript_path` (works only when the API shares a filesystem,
i.e. local dev). Large tool outputs are offloaded to MinIO/S3 **server-side** during
ingest, so the agent only uploads raw text.

## Honest scope note

Hooks carry **tool I/O + lifecycle**, not the assistant's prose or thinking. Full
chain-of-thought reconstruction comes from **transcript ingestion (nhi.4)** — the
transcript uploaded on `Stop`/`SessionEnd` is parsed into the authoritative timeline.
Headless Agent-SDK / cron runs don't fire Claude Code hooks — those capture via the
structured message stream / OpenTelemetry (nhi.11). Same tables, different feeder.

## Verify it's working

```bash
# with the API up and env set, run anything in Claude Code, then:
curl -s "http://localhost:4000/api/v1/runs?limit=5" -H "Authorization: Bearer $CLAUDE_TRACE_TOKEN" | jq
# inspect one run's event timeline:
curl -s "http://localhost:4000/api/v1/runs/<run_id>" -H "Authorization: Bearer $CLAUDE_TRACE_TOKEN" | jq
```
