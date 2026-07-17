# LangGraph code-node + E2B capture bridge — design (atlas #259 M5)

Unifies the **brain** (LangGraph orchestration in `apps/api`) with the **hands** (`claude -p`
coding runs in the E2B `orchestrator/` service), and closes the memory gap so a coding run's
decisions become first-class, queryable platform memory — visible in the run inspector and
available to the reflection/episodic-memory loop.

## Problem

Two facts, established earlier:

1. **The two layers aren't wired.** `apps/api` never calls the orchestrator's `/run`; `claude -p`
   is triggered out-of-band. LangGraph (M5) currently orchestrates only the spec pipeline.
2. **E2B `claude -p` decisions aren't durable platform memory.** In `orchestrator/runner.ts`,
   each `stream-json` event goes to `publishEvent` → `redis.publish` (**pub/sub only**, ephemeral);
   the job record keeps only the **final result** (24h TTL); the full transcript is snapshotted to
   object storage (durable but opaque, for `--resume`). **No `AgentRun`/`AgentTraceEvent` is
   created.** So the run inspector, analytics, and the `reflect` engine (which reads the trace)
   never see a coding run.

## Goals

- A LangGraph **code-node** that dispatches a `claude -p` E2B run and resumes the graph on
  completion — reusing the interrupt/checkpoint machinery already built.
- A **capture bridge**: the E2B run's `stream-json` decisions become `AgentTraceEvent` rows
  (durable, queryable) **and** stream live to the frontend over the existing SSE — so an E2B run
  is indistinguishable from the in-process coding agent in the inspector.
- **Resume coordination** that never leaves a graph stuck `waiting`.

Non-goal: changing how `claude -p` itself is initialized. It runs exactly as today in the E2B
sandbox; we only *dispatch* it and *capture* it.

## Architecture

Push-based capture (the orchestrator pushes to the API as it runs — no long-lived API-side relay):

```
LangGraph "code" node (apps/api)
  ├─ open child AgentRun (runtime="coding_agent", agent_name="claude-code-e2b")
  ├─ orchestrator_client.dispatch_run({wsId, prompt, repoUrl, run_id, stack, ...})
  └─ interrupt()  ──► graph checkpointed, run.status = "waiting"   (worker freed)

E2B orchestrator (claude -p, runner.ts)
  ├─ onEvent(stream-json)  ── POST /runs/{run_id}/agent-events  ─────────────┐
  └─ on done               ── POST /runs/{run_id}/agent-completed {result, transcript_key}

apps/api capture bridge                                                       │
  POST /runs/{run_id}/agent-events   → map_stream_json_event → RunEventWriter │◄─ persists AgentTraceEvent
                                                             └ run_stream.publish ─► SSE ─► frontend EventSource
  POST /runs/{run_id}/agent-completed → ingest transcript (authoritative) → resume the graph
                                        (langgraph_engine.resume_run) or close the child run
```

The frontend is subscribed to `GET /runs/{run_id}/stream` throughout — the **same** SSE it uses
for the in-process agent. The graph pausing does not stop the stream: streaming is driven by the
orchestrator's pushes, not by the graph executing.

### Why streaming stays stable

Live SSE (`run_stream`, Redis pub/sub) is **best-effort**; the persisted `AgentTraceEvent`
timeline is authoritative. The client refetches the canonical `/events` on reconnect and on
`run_completed`, `EventSource` auto-reconnects, and `seq` + id-dedup handle ordering. So dropped
live frames self-heal from the durable trace — the design the run inspector already relies on.

### Event mapping (`stream-json` → `AgentTraceEvent`)

Claude Code `--output-format stream-json` emits: `assistant` (content blocks: `text`, `tool_use`),
`user` (`tool_result`), `result` (final). `map_stream_json_event` mirrors
`coding_agent_runner.map_agent_event`:

| stream-json | AgentTraceEvent rows |
|---|---|
| assistant `text` block | `message` (role=assistant) |
| assistant `tool_use` block | `tool_use` (tool_name, payload=input) |
| user `tool_result` block | `tool_result` (preview, is_error) |
| `result` | not a row — the run outcome/close |

Live per-token deltas (if `--include-partial-messages`) publish ephemeral `*_delta` frames as the
spec engines already do; only the step rows persist.

### Resume coordination (the real reliability concern — not streaming)

The graph is `waiting`; the `agent-completed` POST resumes it. To never hang:

- **Primary:** `agent-completed` → `resume_run(run, result)` (or close the child run if it wasn't a
  graph delegation).
- **Fallback:** a periodic reconcile (extend the stale-run reaper) polls the orchestrator job
  status for `waiting` runs whose E2B job has finished but were never resumed, and resumes/fails
  them. The Postgres checkpointer means any worker can resume — no affinity.

### Auth

Orchestrator→API posts carry a shared secret header (`X-Orchestrator-Secret` ==
`settings.ORCHESTRATOR_INGEST_SECRET`); requests without it are rejected. API→orchestrator uses the
orchestrator's existing `INTERNAL_API_SECRET` bearer.

## Components

**apps/api**
- `services/agent_event_ingest.py` — `map_stream_json_event` (pure) + `ingest_stream_events(db, run, events)` (RunEventWriter).
- `api/agent_bridge.py` — `POST /runs/{id}/agent-events`, `POST /runs/{id}/agent-completed` (secret-gated).
- `services/orchestrator_client.py` — `dispatch_run(...)` (HTTP → orchestrator `/run`); no-op when unconfigured.
- `services/coding_graph.py` (or a node in the existing graph) — the code-node: open child run → dispatch → `interrupt`.
- Settings: `ORCHESTRATOR_URL`, `ORCHESTRATOR_INTERNAL_SECRET`, `ORCHESTRATOR_INGEST_SECRET`.

**orchestrator**
- `runner.ts` — forward `onEvent` → `POST /runs/{run_id}/agent-events`; on done → `POST /agent-completed`. Config: `API_BASE_URL`, `API_INGEST_SECRET`, and `run_id` threaded through `RunInput`.

## Build order

1. **Capture bridge (API)** — mapper + ingest endpoints + tests. *Independently valuable: captures
   E2B runs into the inspector + reflection even before the code-node exists.* ← unit-testable now.
2. **Orchestrator client + settings** — API→orchestrator dispatch. ← unit-testable (mock HTTP).
3. **Code-node + resume wiring** — dispatch → interrupt; `agent-completed` → resume. ← unit-testable (mock client).
4. **Orchestrator forwarding** — runner.ts pushes events/completion. ← typecheck now; **needs live E2B + orchestrator to validate end-to-end.**
5. **Reconcile fallback** — reaper resumes stuck `waiting` graph runs.

Steps 1–3 are fully unit-testable in `apps/api`. Step 4 (orchestrator forwarding) and the true
end-to-end (real E2B sandbox streaming through to the browser) require a running orchestrator +
E2B and are validated in a live/QA environment.
