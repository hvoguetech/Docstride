# Agent Telemetry Capture — Hook Install Guide (nhi.3)

This wires Claude Code's hooks to stream agent **runs** and **tool-call timelines**
into Postgres (large payloads offloaded to MinIO), correlated to the bead/issue an
agent is working.

## Quick install — `ros-cli` (recommended)

Rather than wiring `.claude/` by hand, the [`ros-cli`](../packages/cli/README.md)
installer sets up a machine in one command — the repo's centrally-managed **skills**
(pulled live from the platform's skills API) **plus** these telemetry **hooks**:

```bash
# skills + hooks into ./.claude (prompts before installing hooks)
npx ros-cli init marut/atlas --key gpc_…

# hooks only, no prompt (CI / scripted onboarding)
npx ros-cli init --hooks-only --yes

# fully offline — skills baked into the package + the inert hooks, no network
npx ros-cli init --offline
```

For hooks it does exactly what the manual **Activation** steps below automate: copies
`.claude/hooks/telemetry.sh`, scaffolds `telemetry.env.example`, and idempotently merges
the hook entries into `.claude/settings.json` (non-destructive — existing hooks are kept).
It does **not** turn capture on: the wrapper stays inert until you set `CLAUDE_TRACE_URL`
(step 2). Skills are inert markdown and install without a prompt; hooks are consent-gated.
See [`packages/cli/README.md`](../packages/cli/README.md) for `--global`, `--dir`, and
`ros bundle` (refresh the offline snapshot).

The rest of this doc is the underlying reference — read it if you're wiring hooks by hand
or want to know exactly what each hook captures.

## What's already in place

- **Ingest API** — `POST /api/v1/telemetry/event` (`apps/api/app/api/telemetry.py`).
  Dispatches by `hook_event_name`; writes `AgentRun` + `AgentTraceEvent` rows.
- **Wrapper script** — `.claude/hooks/telemetry.sh`. Reads the hook JSON from stdin
  and forwards it to the ingest API. **Inert unless `CLAUDE_TRACE_URL` is set** and
  always exits 0, so it can never block or slow a tool call.
- **Run lifecycle** — runs open/bind at `/agent/claim-issue` (nhi.2); these hooks add
  the per-step event timeline.

## Activation (you do this deliberately)

> Setting up a fresh machine? `npx ros-cli init --hooks-only` (see [Quick install](#quick-install--ros-cli-recommended))
> performs steps 1 below for you. Step 2 (turning capture on) is always deliberate.

### 1. Hooks are already wired in `.claude/settings.json` ✅

As of 2026-06-24 the telemetry hooks are **already merged** into the committed
`.claude/settings.json` — `SessionStart` (alongside `bd prime`), `PostToolUse`,
`Stop`, `SubagentStop`, and `SessionEnd`, each invoking
`${CLAUDE_PROJECT_DIR}/.claude/hooks/telemetry.sh`. Because that wrapper is inert
until `CLAUDE_TRACE_URL` is set, shipping them is safe — capture stays OFF for
anyone who hasn't opted in. Nothing to do here unless you removed them (use
`settings.local.json` to override per-developer).

### 2. Export the env vars (turns capture ON)

Copy the tracked template and source it (the real `.claude/telemetry.env` is
gitignored so the token never lands in git), or export directly:

```bash
cp .claude/telemetry.env.example .claude/telemetry.env   # set the token, then:
source .claude/telemetry.env
# — or export directly —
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

## Headless / cron feeder — OpenTelemetry → OTLP receiver (planned, nhi.11)

Claude Code hooks only fire in an **interactive** session. **Headless Agent-SDK and cron runs** emit no hooks, so
they need a different feeder — but they must land in the **same `AgentRun` / `AgentTraceEvent` tables**, with the
same bead correlation, so the run inspector, fleet board, rework diagnostics, and the Atlas reputation/cost/exec
rollups treat them identically. The standard for this is **OpenTelemetry** (GenAI semantic conventions). We adopt
OTel as a **wire format only** — terminate it at our own API and map it onto our tables. No vendor backend, no data
fork, no lock-in.

```
Agent-SDK / cron run                 Our API (new)                         Existing (reused)
────────────────────                 ─────────────                         ─────────────────
OTel tracer, gen_ai.* spans   ──►    POST /api/v1/telemetry/otlp/v1/traces  run_lifecycle.open_run / close_by_session
OTLP/HTTP (JSON), Bearer key          (OTLP receiver; exporter base =       blob_store.store_with_preview (MinIO)
                                       /api/v1/telemetry/otlp)              run_stream._publish_live (SSE → fleet/inspector)
                                      span → AgentTraceEvent rows           RunBead correlation (same session_id)
                                      trace/session → AgentRun
```

Keep it **dependency-light**, consistent with `transcript_parser` (stdlib-only): accept **OTLP/HTTP + JSON** and
parse the payload directly rather than pulling the full OTel server SDK. (Add `opentelemetry-proto` only if a
protobuf exporter is required; JSON export covers the Agent-SDK and an OTel Collector sidecar.)

### Span → row mapping

| OTel | → | Our model | Notes |
|---|---|---|---|
| resource/span attr `atlas.session_id` (or `gen_ai.conversation.id`) | → | `AgentRun.session_id` | idempotency + correlation key; `open_run` is keyed on it (same as hooks) |
| root/agent span start–end | → | `AgentRun.started_at` / `ended_at` | from span timestamps |
| span status OK / ERROR | → | `AgentRun.status` | OK→`completed`, ERROR→`failed` (`RUN_STATUSES`) |
| `gen_ai.request.model` / `gen_ai.response.model` | → | `AgentRun.model` (+ per-event `payload.model`) | |
| Σ `gen_ai.usage.input_tokens`+`output_tokens`(+cache) | → | `AgentRun.total_tokens` | **attribute once per turn** (same rule as the parser fix) — don't double-sum across child spans |
| model × tokens | → | `AgentRun.total_cost` | via the `model_prices` table (Atlas Stream D) |
| resource attrs `atlas.git_branch/commit/cwd`, `gen_ai.agent.name` | → | `AgentRun.git_branch/commit/cwd/agent_name` | carried as resource attributes by the SDK wrapper |
| LLM / `chat` span (+ its message events/logs) | → | `AgentTraceEvent` type `message` / `thinking` | assistant prose/thinking arrive as span events or log records |
| `execute_tool` span, `gen_ai.tool.name`, input attrs | → | `AgentTraceEvent` type `tool_use` | tool result / large output → `preview` + `blob_key` (server-side MinIO offload, same as hooks) |
| tool span ERROR status | → | `AgentTraceEvent.is_error` + type `error` | |
| `span_id` / `parent_span_id` | → | event id / `parent_event_id` | resolve via a `span_id → row` map, exactly like transcript ingest resolves `parentUuid` |
| span start order | → | `AgentTraceEvent.seq` | monotonic per run |
| span start / (end − start) | → | `AgentTraceEvent.started_at` / `duration_ms` | **bonus: fixes the dormant per-event timing** — OTel spans carry the real durations the transcript drops |

### Correlation, reuse, idempotency

- **Beads correlation is unchanged:** the headless run sets `atlas.session_id` and calls `POST /agent/claim-issue`
  with that same id (or the receiver binds from an `atlas.issue_number` / `bead_external_ref` resource attr on the
  first span), so `bind_bead` links run → issue exactly as the interactive path does.
- **Reuse:** `open_run` / `close_by_session`, `blob_store.store_with_preview`, `run_stream._publish_live` (so
  headless runs show live in the fleet/inspector too), and the one-event-per-turn token rule.
- **Idempotency:** tag inserted rows `payload._source='otel'` (alongside `'live'` / `'transcript'`) so a re-export
  replaces cleanly, mirroring `ingest_transcript`'s `_source` dedup.

### Explicitly out of scope
- We do **not** OTel-ify the interactive Claude Code hook path — it already works and carries tool I/O the SDK
  stream may not.
- We do **not** ship telemetry to a vendor backend (Langfuse / LangSmith / Helicone / …) — these tables stay the
  system of record next to beads/specs/gates/goals.

### Open questions
- OTLP **JSON vs protobuf** (start with JSON).
- Direct **SDK export vs an OTel Collector sidecar** pointed at `/v1/traces`.
- How the Agent-SDK surfaces **prompts/completions** (span events vs logs, possibly redacted) → our
  `message` / `thinking` events.

## Verify it's working

```bash
# with the API up and env set, run anything in Claude Code, then:
curl -s "http://localhost:4000/api/v1/runs?limit=5" -H "Authorization: Bearer $CLAUDE_TRACE_TOKEN" | jq
# inspect one run's event timeline:
curl -s "http://localhost:4000/api/v1/runs/<run_id>" -H "Authorization: Bearer $CLAUDE_TRACE_TOKEN" | jq
```
