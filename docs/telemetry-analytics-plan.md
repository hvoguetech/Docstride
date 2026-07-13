# Telemetry Analytics Platform — Plan

Deepen the existing agent telemetry into a full **capture → store → query → analyze →
present** analytics platform. This plan is grounded in the current implementation
(`agent_runs` / `agent_trace_events`, `telemetry.py`, `run_stream`, `run_analysis`,
`fleet`, `rework`, `cost_service`, `ci_reporting`) and specifies what to add at each layer.

---

## 0. Goals & non-goals

**Goals**
- Capture *deep* per-turn/per-tool telemetry (latency, token breakdown, error taxonomy, retries, cache, sub-agent trees) — you can only analyze what you record.
- Store it so cross-run, time-series, and cohort analysis are fast at scale (millions of events).
- Expose a governed **analytics query API** (time-series, breakdowns, distributions, percentiles, funnels) plus a **semantic metric registry** shared by UI + LLM.
- Provide **analysis**: percentiles/trends, anomaly detection, error clustering, agent/model comparison, spec-churn impact, and LLM-assisted root-cause + natural-language querying.
- Ship an **Analytics/Insights front-end** (repo + workspace scope) with real charts, drill-down to the run inspector, and a live "burn rate."

**Non-goals (initially)**
- Replacing the live run inspector / fleet (they stay; analytics complements them).
- A separate OLAP cluster (ClickHouse) on day one — Postgres-first, with a documented escape hatch.
- Full APM of the API service itself (this is *agent-run* analytics, not infra observability).

---

## 1. Current state (grounded)

**Capture.** Claude Code hooks → `POST /api/v1/telemetry/event` (`telemetry.py`), enriched by an authoritative transcript backfill (`transcript_parser.py`). Model: `AgentRun` (session, agent, model, git, status, `total_tokens`, `total_cost`, `spec_revision_id`, `last_seen`) + `AgentTraceEvent` (seq, type ∈ {message, thinking, tool_use, tool_result, error, subagent, context_snapshot}, `tool_name`, `tokens`, `duration_ms`, `is_error`, `payload` JSONB, `blob_key`). Large payloads → object store (`object_store.py`, `traces/{run_id}/{seq}.txt`). Cost = blended `ModelPrice` × undifferentiated tokens.

**Retrieve/analyze.** `runs.py` (list/summary/events/blob/SSE), `run_analysis.py` (pairwise run diff, outcome links, annotations — no LLM), `fleet.py` (live snapshot + counts, tenant-scoped via `_accessible_repo_ids`), `rework.py` (attempt hotspots, attempt-diff), `ci_reporting.py` (`test_case_stats` flakiness CTE), `cost_service.issue_cost`. Celery/Redis runs **only** the stale-run reaper.

**Front-end.** Run inspector (timeline, replay, annotations, per-event tokens/duration, run totals), fleet dashboard (SSE), rework, run-diff. **No charting library** (`frappe-gantt` present but unused). shadcn/ui + Tailwind + lucide; TanStack Query + `EventSource` SSE. No analytics/insights page.

---

## 2. Gap analysis

| Area | Have | Missing for deep analytics |
|------|------|----------------------------|
| Tokens | undifferentiated `total_tokens` | input/output/**cache-read/cache-create** split per event → cache-hit %, true cost |
| Latency | optional `duration_ms`, rarely set | reliable per-tool/per-turn wall-clock, queue vs exec, p50/p95/p99 |
| Errors | `is_error` boolean | error **taxonomy** (type/code/category), message hash, ret/repro signal |
| Retries | — | attempt number, retry reason, success-on-Nth |
| Turns | per-event only | per-**turn** rollup (tokens, tools, duration) |
| Sub-agents | `parent_event_id` | tree depth/breadth/parallelism metrics |
| Provenance | agent/model/git | **session source** (CLI/MCP/web/automation), client/agent version, steering count |
| Tenancy | join via `Issue.repository_id` | denormalized `repository_id`/`workspace_id` on runs for fast slicing |
| Aggregation | run-time GROUP BY, counts | time-series rollups, percentiles, cohorts/funnels, cross-run distributions |
| Analysis | pairwise diff, hotspots | anomaly detection, error clustering, LLM root-cause, NL query |
| Storage | single unpartitioned tables | partitioning, retention/archival, orphaned-blob GC |
| UI | inspector/fleet/rework | charts, trends, breakdowns, saved views, drill-down |

---

## 3. Target architecture (five layers + cross-cutting)

```
Claude Code / agents ──hooks──▶ (L1) CAPTURE  telemetry.py + transcript_parser (enriched)
                                     │  writes agent_runs / agent_trace_events (+ new cols)
                                     ▼
                              (L2) STORE
                                 • OLTP: partitioned events (source of truth, drill-down)
                                 • Dimensional facts: run_facts, event_facts (denormalized)
                                 • Rollups: run_metrics_hourly/daily (Celery-beat + continuous agg)
                                 • Blobs: object store (+ retention/GC), secret-scrubbed
                                     ▼
                              (L3) QUERY API  /analytics/*  (semantic metric registry)
                                 time-series · breakdowns · percentiles · cohorts · top-N
                                     ▼
                              (L4) ANALYZE  batch + on-demand
                                 percentiles/trends · anomaly · error clustering ·
                                 agent/model compare · spec-churn impact · LLM root-cause / NL query
                                     ▼
                              (L5) PRESENT  /{owner}/{repo}/analytics + /workspaces/{slug}/analytics
                                 recharts dashboards · drill-down to run inspector · live burn-rate
```

Cross-cutting: multi-tenant scoping (reuse `_accessible_repo_ids`), secret scrubbing, retention, sampling/volume control, backfill.

---

## 4. Layer 1 — Deepen capture (schema + ingest)

**Principle:** enrich first; analytics quality is bounded by capture fidelity. All additive, nullable columns (no breakage), backfillable from the stored transcripts.

### 4.1 `AgentTraceEvent` — new columns
- Tokens: `input_tokens`, `output_tokens`, `cache_read_tokens`, `cache_creation_tokens` (int, nullable). Keep `tokens` as the sum for back-compat.
- Latency: make `duration_ms` reliable; add `started_at`/`ended_at` where available; optional `queued_ms`.
- Errors: `error_type` (e.g. `tool_error`, `timeout`, `permission`, `nonzero_exit`, `parse`), `error_code` (e.g. bash exit code), `error_message_key` (blob) — parsed from tool_result.
- Tool detail: `tool_exit_code`, `attempt_number`, `retry_of_event_id` (for retry chains).
- Turn grouping: `turn_index` (assistant reasoning cycle) so turn-level rollups are cheap.

### 4.2 `AgentRun` — new columns (denormalized dims + provenance)
- `repository_id`, `workspace_id` (denormalized at bind time → fast tenant slicing without the Issue join).
- `session_source` (`claude_cli` | `mcp` | `web` | `automation`), `client_version`, `agent_version`.
- Cost precision: `input_tokens`/`output_tokens`/`cache_*` rollups; keep `total_cost` but compute from the split when available.
- Outcome signal: `error_count`, `tool_call_count`, `turn_count`, `subagent_count`, `spec_stale_at_close` (bool: `spec_revision_id != Document.current_revision_id`).

### 4.3 Ingest changes
- `transcript_parser.py`: persist the `usage` split (already parsed but discarded) onto events; set `turn_index`; classify tool errors into `error_type`/`tool_exit_code` from `tool_result`.
- `telemetry.py` `HookEvent`: accept `session_source`, `client_version`, `duration_ms`, `queued_ms` (hook already can send more); the hook (`telemetry.sh`) enriches with source/version.
- `run_lifecycle.bind_bead`: stamp `repository_id`/`workspace_id` on the run.
- **Backfill job**: re-run `transcript_parser` over stored `raw_transcript_key`s to populate the new fields historically (idempotent re-ingest already exists).

### 4.4 `ModelPrice` — split rates
- Add `cache_read_per_1k`, `cache_write_per_1k` (input/output already implied). Compute exact cost from the token split; keep blended fallback. Flag `cost_is_exact` vs approximate on the run.

---

## 5. Layer 2 — Storage & rollups

**Decision: Postgres-first.** Keep the OLTP tables as the drill-down source of truth; add a thin dimensional + rollup layer in the same Postgres. Only introduce a columnar store (ClickHouse/DuckDB-over-Parquet) if event volume or ad-hoc scan latency forces it (documented escape hatch, §9.5).

### 5.1 Partition the hot table
- Convert `agent_trace_events` to **monthly range partitions on `created_at`** (declarative partitioning). Keeps recent-window scans fast; enables cheap drop/archive of cold partitions. Migration: create partitioned table, backfill, swap.

### 5.2 Fact + rollup tables (the analytics substrate)
- `run_metrics_hourly` / `run_metrics_daily` — pre-aggregated by `(bucket, workspace_id, repository_id, agent_name, model, session_source, status)` with measures: `run_count`, `input/output/cache tokens`, `cost`, `duration_ms` (sum + a t-digest/`percentile`-friendly sketch), `error_runs`, `stale_spec_runs`.
- `tool_metrics_daily` — by `(day, repo, tool_name)`: `calls`, `errors`, `duration_ms` percentiles, `tokens`.
- Populate via **Celery-beat** jobs (extend `celery_app.beat_schedule`; incremental, watermark on `created_at`). Optionally TimescaleDB **continuous aggregates** if we adopt the extension (Railway supports it) — but plain scheduled rollups are enough to start.

### 5.3 Retention & GC
- Config-driven retention: keep raw events N days (e.g. 90), rollups indefinitely. Cold partitions → export to object store (Parquet) then drop.
- **Orphaned-blob GC**: a scheduled job deletes `traces/{run_id}/*` for pruned runs (cascade deletes DB rows but not blobs today — real gap).

---

## 6. Layer 3 — Query/analytics API + semantic layer

### 6.1 Semantic metric registry (single source of truth)
A declarative registry (Python module, mirrored to a TS type for the UI) defining **metrics** (`cost`, `tokens`, `runs`, `error_rate`, `p95_duration`, `cache_hit_rate`, `attempts_per_issue`, `stale_spec_rate`) and **dimensions** (`time`, `workspace`, `repo`, `agent`, `model`, `session_source`, `tool`, `status`, `issue`). Each metric = SQL expression + allowed dimensions + default granularity. This keeps the UI, API, and LLM composing the *same* governed definitions (no ad-hoc SQL sprawl, no metric drift).

### 6.2 Endpoints (`/api/v1/analytics/...`, tenant-scoped)
- `GET /analytics/timeseries?metric=&granularity=hour|day|week&dimensions=&filters=&range=` → series per dimension combo (served from rollups).
- `GET /analytics/breakdown?metric=&by=&range=&filters=` → top-N grouped totals (cost by model, errors by tool).
- `GET /analytics/distribution?metric=duration|tokens|cost&by=&range=` → histogram + p50/p90/p95/p99 (Postgres `percentile_cont` / t-digest).
- `GET /analytics/cohort?...` and `GET /analytics/funnel?...` → e.g. "% of issues needing ≥N attempts," "spec → agent_ready → shipped" funnel.
- `GET /analytics/top-runs?order=cost|duration|errors&range=` → drill-down entry to the run inspector.
- `GET /analytics/summary?scope=repo|workspace&range=` → KPI header (runs, cost, error rate, p95, cache-hit, Δ vs prior period).

All reuse `_accessible_repo_ids` for scoping (fail-closed), take a bounded `range`, and read from rollups (fast) with a raw-events fallback for the current partial bucket.

---

## 7. Layer 4 — Analysis engine

Batch (Celery-beat) + on-demand, all grounded in the structured facts (not raw blobs) so results are cheap, reproducible, and cite specific runs/events.

- **Percentiles & trends** (rollup-native): p50/p95/p99 duration/tokens/cost by dim; period-over-period deltas.
- **Anomaly detection**: per (repo, agent, metric) rolling baseline (mean/σ or MAD); flag runs/buckets beyond threshold (e.g. cost 3σ over agent's norm, error-rate spike). Store `analytics_anomalies` for the UI + alerts.
- **Error clustering**: embed error messages (reuse `llm_router` embeddings, already used for dedup) → cluster → label each cluster with the LLM → "top failure modes this week" with example runs. Extends `is_error` into a taxonomy.
- **Pattern mining across runs**: generalize `rework.get_attempt_diff` to N runs — recurring tool-call signatures, failure loops, "agents keep re-reading the same file." Feeds the rework view.
- **Agent/model comparison**: cost/quality/latency/error per agent×model, holding issue-type constant — "which model is cheapest per shipped issue?"
- **Spec-churn impact**: quantify rework cost when `spec_stale_at_close` — "$X and N attempts lost to spec changes."
- **LLM root-cause ("why did this run fail?")**: on demand, feed the structured timeline + error cluster + outcome to the LLM (`llm_router.complete`) → a cited explanation. Never the audit source of truth; advisory, gated by key presence (graceful no-op without a key).
- **Natural-language query ("Ask your telemetry")**: LLM translates a question into a **metric-registry query** (not raw SQL) → executed through the governed API → charted. Safe because it can only emit registered metrics/dimensions/filters.

---

## 8. Layer 5 — Front-end analytics

### 8.1 Charting
Add **`recharts`** to `apps/web` (React-native, composes with shadcn/Tailwind, low effort for line/bar/area/pie/histogram). A thin `components/charts/*` wrapper (themed to the design tokens) so pages stay declarative. (`visx` only if we need bespoke viz later.)

### 8.2 Surfaces
- **Repo analytics** `/{owner}/{repo}/analytics` (RepoNav entry next to Runs/Rework): KPI header; cost & token trends; error-rate trend; cost-by-model / errors-by-tool breakdowns; duration distribution (p95); rework cost; top-cost/top-error runs → click into the inspector.
- **Workspace analytics** `/workspaces/{slug}/analytics`: cross-repo rollups, agent/model comparison, budget vs actual, anomaly feed.
- **Live burn-rate** on `/fleet`: reuse the SSE stream to show a streaming tokens/cost-per-minute meter + active-run efficiency (complements the static stat strip).
- **"Ask" panel**: NL question → chart, on both scopes.
- **Saved views / exports**: persist filter+metric combos; CSV/Parquet export for compliance.

### 8.3 Data/consumption
Reuse `useApiQuery`/`apiFetch` for analytics endpoints; reuse the `EventSource` pattern for the live meter. Charts consume the `/analytics/*` shapes directly (registry-typed).

---

## 9. Cross-cutting

1. **Tenancy**: every analytics read intersects `_accessible_repo_ids`; rollups carry `workspace_id`/`repository_id` so scoping is a WHERE, not a join.
2. **Secrets/PII** (important): transcripts + tool I/O can contain tokens/keys/customer data. Add a **scrub pass** on ingest (regex/entropy redaction before blob store) and keep analytics on structured facts, not raw text. Access to raw blobs stays behind repo access.
3. **Volume/sampling**: high-frequency `tool_result` events dominate. Options: keep all (partitioned) short-term; sample verbose event *bodies* (not counts) for cold storage; config caps.
4. **Cost of the platform**: rollups make dashboards O(buckets) not O(events); LLM analysis is opt-in and cached.
5. **Migration/backfill**: additive nullable columns; partition swap with backfill; re-ingest transcripts to populate new fields; rollups seeded from history once.
6. **Escape hatch**: if Postgres rollups stop scaling, mirror `event_facts` to ClickHouse or export Parquet for DuckDB ad-hoc — the semantic layer/API stay the same.

---

## 10. Phased roadmap

- **Phase 0 — Capture depth** (foundation): schema additions (§4.1–4.4), ingest/transcript enrichment, model-price split, transcript backfill. *Acceptance:* new fields populated for new + backfilled runs; exact cost when token split present.
- **Phase 1 — Storage substrate**: partition `agent_trace_events`; `run_metrics_hourly/daily` + `tool_metrics_daily`; Celery-beat rollup jobs; retention + orphan-blob GC. *Acceptance:* rollups match raw within tolerance; cold-partition archive works.
- **Phase 2 — Query API + registry**: semantic registry; `/analytics/{summary,timeseries,breakdown,distribution,top-runs}`, tenant-scoped, rollup-backed. *Acceptance:* documented endpoints, p95 query <200ms on a year of data.
- **Phase 3 — Analytics UI**: add recharts; repo + workspace dashboards; drill-down; live burn-rate. *Acceptance:* KPIs + trends + breakdowns + distribution render, click-through to inspector.
- **Phase 4 — Advanced analysis**: anomaly detection + feed; error clustering; agent/model compare; spec-churn impact; LLM root-cause + NL "Ask." *Acceptance:* anomalies surfaced, clusters labeled, NL query returns a governed chart.
- **Phase 5 — Scale/ops (optional)**: columnar mirror / ad-hoc; alerting (budget/anomaly → Slack); exports.

Each phase is independently shippable and behind the existing tenant scoping.

---

## 11. Decisions (locked 2026-07-02)

1. **Storage** — **Plain Postgres first**: monthly range partitions on `agent_trace_events` + Celery-beat rollup tables. No new infra dependency; adopt TimescaleDB later only if volume/scan latency forces it (§5.1, §9.6).
2. **Retention** — **Raw events + blobs: 90 days**, then archive to Parquet (object store) and drop the partition; **rollups/metrics kept indefinitely**. Revisit if compliance needs longer raw retention (interacts with decision 5).
3. **Scope order** — **Repo-level analytics first** (`/{owner}/{repo}/analytics`); workspace rollups build on the same facts and come next.
4. **LLM analysis** — **Deferred to Phase 4**. Ship deterministic metrics/charts (Phases 0–3) first; root-cause + NL "Ask" layer on top, opt-in, graceful without a key.
5. **Secrets** — **Redact obvious secrets on ingest** (API keys/tokens via regex + entropy heuristics) before blob store; keep remaining content raw behind repo access. Analytics runs on structured facts, not raw text.
6. **Alerting** — **Deferred to Phase 5**. Prove anomaly-detection accuracy before wiring budget/anomaly → Slack.
