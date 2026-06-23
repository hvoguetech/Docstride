# Postgres Consolidation — Drop Dolt/beads from the Product Runtime

**Status:** approved direction; ready to implement
**Audience:** the implementing agent + reviewer
**Goal:** make Postgres the single source of truth for task management and remove Dolt
from the product runtime, keeping `bd`/Dolt (if at all) only as optional local-dev tooling.

---

## 0. Why this is safe (read first)

A code audit (two independent traces) established:

1. **Dolt is already non-functional in the deployed cloud image.** The Dockerfile installs
   the `dolt` binary but **never starts a `dolt sql-server`** and does **not install `bd`**.
   At runtime `get_dolt_engine()` fails to reach `localhost:3306`, falls through to a
   `dolt sql` CLI subprocess against an **empty** `.beads/embeddeddolt` dir, and every Dolt
   read returns `[]`/`False`. The startup command provisions and seeds **Postgres only**.
2. **The entire critical path already runs on Postgres** — Issue CRUD, claim/lock, gates,
   close gate, spec readiness lifecycle, acceptance criteria, document history, agent
   telemetry (bucket A below).
3. **Every marquee Dolt capability is unused** — data branching, git-remote issue sync
   (`refs/dolt/data`), and full row-level time-travel/blame have **zero** backend usages
   (bucket C).

So this is **deleting dead/half-wired code and backfilling two small tables**, not a data
migration. Because Dolt isn't functioning in prod, the user-facing risk is ~nil; the work is
code-surface cleanup. The one caveat is **local dev**, where a developer may have a working
Dolt server — see §5 (data backfill) before deleting.

---

## 1. Scope map (from the audit)

### (A) Already pure-Postgres — leave as-is, no work
| Feature | Where |
|---|---|
| Issue CRUD: state, priority, assignees, labels, milestone/epic, comments | `models/issue.py` |
| Claim / lock (`is_locked/locked_by_id/locked_at/lock_reason`) | `models/issue.py:157`, `api/agent.py:545` |
| Transition + close gates | `services/gate_checker.py` |
| Spec readiness lifecycle + needs_rework reroute | `models/document.py:40`, `gate_checker.py:398`, `agent.py:678` |
| Acceptance criteria (source of truth) | `gate_checker.py:292` |
| Document version history | `DocumentRevision` `models/document.py:292` |
| Agent execution history / telemetry | `models/agent_trace.py` |

### (B) Dolt-only AND used → **backfill on Postgres** (this plan's real work)
| Feature | Today (Dolt) | Backfill |
|---|---|---|
| Cross-issue dependency graph + ready/blocked queue | `dependencies` table + `ready_issues` view; `beads.py:340`, `beads_api.py:703` | `issue_dependencies` table + a "ready" query (§2.1) |
| Bead activity/event log | Dolt `events` table; `beads.py:134,354`; UI at `agent.py:338` | `issue_events` table (§2.2) |
| Spec-staleness ("did the spec move") | `dolt_diff` `spec_transactions.py:139` | re-home on `DocumentRevision` (§4, Phase 4); timestamp fallback already exists |
| Spec-churn (`/spec-churn`) | `dolt_diff` + `AgentRun.dolt_snapshot` `rework.py:467` | re-home on `DocumentRevision`, or retire; degrades to `available:false` today |

### (C) Dolt-only AND unused → **delete for free**
Issue-data branching · git-remote distributed issue sync · full `dolt_log`/`dolt_blame`/`AS OF`.
No replacement needed.

---

## 2. New schema (the backfill)

> **Schema gotcha** (`dev-postgres-db-has-no-alembic-version-table`): `provision_schema()` =
> `create_all()` + idempotent `sql/manual/*.sql`. `create_all` **creates missing tables** (so
> defining these as SQLAlchemy models is enough for fresh DBs and adds them to the existing
> dev DB) but **never ALTERs** an existing table. We add only **new tables** here, so models
> suffice — but we also ship an idempotent `sql/manual/` file as the safety net and to match
> the established pattern. UUID PKs follow the existing model convention (ORM-side
> `default=uuid.uuid4`; no DB-side default).

New file: `apps/api/sql/manual/2026-06-23_add_issue_dependencies_and_events.sql`

### 2.1 `issue_dependencies` — the dependency graph
```sql
CREATE TABLE IF NOT EXISTS issue_dependencies (
    id                   UUID PRIMARY KEY,
    issue_id             UUID NOT NULL REFERENCES issues(id) ON DELETE CASCADE,
    depends_on_issue_id  UUID NOT NULL REFERENCES issues(id) ON DELETE CASCADE,
    type                 VARCHAR(32) NOT NULL DEFAULT 'blocks',  -- blocks | related | parent
    created_by           UUID REFERENCES users(id),
    created_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_issue_dep UNIQUE (issue_id, depends_on_issue_id, type),
    CONSTRAINT ck_issue_dep_no_self CHECK (issue_id <> depends_on_issue_id)
);
CREATE INDEX IF NOT EXISTS ix_issue_dep_issue       ON issue_dependencies(issue_id);
CREATE INDEX IF NOT EXISTS ix_issue_dep_depends_on  ON issue_dependencies(depends_on_issue_id);
```
**Semantics:** a row `(issue_id=A, depends_on_issue_id=B, type='blocks')` means **B blocks A**
(A depends on B). Mirrors the Dolt `dependencies` table (`beads.py:386`).

**The ready-query** (replaces the Dolt `ready_issues` view; serves `GET /beads/queue`):
```sql
SELECT i.*
FROM issues i
WHERE i.repository_id = :repository_id
  AND i.state = 'open'
  AND NOT EXISTS (
      SELECT 1 FROM issue_dependencies d
      JOIN issues b ON b.id = d.depends_on_issue_id
      WHERE d.issue_id = i.id
        AND d.type = 'blocks'
        AND b.state <> 'closed'          -- a blocker that isn't done keeps A blocked
  )
ORDER BY CASE i.priority
           WHEN 'critical' THEN 0 WHEN 'high' THEN 1
           WHEN 'normal'   THEN 2 WHEN 'low'  THEN 3 ELSE 4 END,
         i.created_at;
```
> Decide whether the queue should exclude already-claimed work. The current Dolt path does
> not; claim contention is resolved at claim time (HTTP 423). Keep that behavior — do **not**
> add `AND NOT i.is_locked` unless you also want claimed items hidden from the queue.

### 2.2 `issue_events` — the activity log
```sql
CREATE TABLE IF NOT EXISTS issue_events (
    id             UUID PRIMARY KEY,
    issue_id       UUID NOT NULL REFERENCES issues(id) ON DELETE CASCADE,
    repository_id  UUID REFERENCES repositories(id) ON DELETE CASCADE,
    event_type     VARCHAR(64) NOT NULL,   -- claimed | closed | blocked | dependency_added | status_changed | ...
    actor_id       UUID REFERENCES users(id),
    actor_name     VARCHAR(255),
    payload        JSONB,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_issue_events_issue ON issue_events(issue_id, created_at);
CREATE INDEX IF NOT EXISTS ix_issue_events_repo  ON issue_events(repository_id, created_at);
```
Mirror the columns the Dolt `events` table / `emit_event` (`beads.py:134`) actually wrote —
confirm against that function and add any missing field before finalizing.

### 2.3 Models
Add `apps/api/app/models/issue_dependency.py` (`IssueDependency`) and
`apps/api/app/models/issue_event.py` (`IssueEvent`); register both in
`apps/api/app/models/__init__.py` so `create_all` picks them up. Add relationships on `Issue`
(`dependencies`, `dependents`, `events`) as needed by the services.

---

## 3. Re-point checklist (Dolt call → Postgres)

All of these currently route through `services/beads.py` (`dolt_query`/`dolt_execute`/
`emit_event`) or call `beads_service.*`. Re-point each:

| Current (Dolt) | Re-point to (Postgres) |
|---|---|
| `beads_service.get_ready_tasks()` (`beads.py:340`) | the ready-query §2.1 |
| `beads_service.get_dependencies(id)` (`beads.py:378`) | `SELECT … FROM issue_dependencies WHERE issue_id = …` |
| `beads_service.add_dependency(child,parent)` (`beads.py:386`) | `INSERT INTO issue_dependencies …` |
| `beads_service.get_bead/find_by_external_ref/list_all` | `Issue` queries (by `id`/`external_ref`) |
| `beads_service.update_bead(...)` | `Issue` UPDATE |
| `beads_service.create_bead/_create_bead_sql` (`beads.py:191,276`) | `Issue` INSERT |
| `beads_service.emit_event(...)` (`beads.py:134`) | `INSERT INTO issue_events …` |
| `beads_service.get_activity_log()` (`beads.py:354`) | `SELECT … FROM issue_events …` |

Endpoint/handler edits (`api/beads_api.py` unless noted):
- `GET /beads/queue` (`:703-799`): drop the Dolt-first branch + `"source":"dolt"`; always use
  the ready-query; keep the `Issue.number` enrichment. Remove the weak section-order fallback
  (`:747-784`) once real deps exist.
- `POST /beads/{id}/close` → `_gate_and_close_bead` (`:47-135`): keep the Postgres AC/staleness
  gate reads; **replace** the Dolt `UPDATE issues SET status='closed' …` (`:109`) with
  `Issue.state = 'closed'`; **replace** `emit_event` with an `issue_events` insert; keep
  `advance_specs_to_done` + section status.
- `POST /beads/sync-issues` (the one-way bridge, `:232-343`): **delete** — nothing to mirror
  once Dolt is gone. Remove its route + `_sync_project_board` if unused elsewhere.
- `POST /beads/sync-sections` (`:536-699`) + create/decompose/dependency (`:963-1209`): make
  decomposition create **`Issue` rows + `issue_dependencies` edges** directly in Postgres
  (today it creates Dolt beads). Reuse `BeadMapping`/`external_ref` as the section↔issue link
  for now.
- dashboard (`:393-447`), specs (`:450-492`), releases (`:495-532`), activity (`:803-813`):
  re-point reads to Postgres `Issue`/`issue_events`.
- `api/agent.py` event emits (`:205,291,731,868`) and `update-ac-status` bead-metadata
  fallback (`:907-961`): switch emits to `issue_events`; **delete** the bead-metadata AC path
  (the authoritative gate already reads only Postgres `AcceptanceCriterion`).
- `services/spec_transactions.py` (`:84,108,159`) and `api/rework.py` (`:99,557`): see Phase 4.
- `services/run_lifecycle.py` + `AgentRun.dolt_snapshot` (`models/agent_trace.py:80`): stop
  populating `dolt_snapshot`; leave the column nullable/deprecated (removing a column needs a
  manual ALTER — defer to a later cleanup).

Delete after all callers are re-pointed:
- `services/beads.py` Dolt engine + `dolt_query`/`dolt_execute`/`dolt_execute_rowcount` + CLI
  fallback (keep the file only if a thin Postgres-backed shim is cleaner than touching every
  caller — prefer deleting).
- `apps/api/Dockerfile`: remove the `dolt` binary install and the `.beads/embeddeddolt` mkdir.
- The `"source"` discriminators in API responses → simplify to always-Postgres.

Keep (vestigial, harmless): `Issue.external_ref`, `BeadMapping`. Mark deprecated; remove in a
later pass once nothing reads them.

---

## 4. Spec-staleness & churn (the two real `dolt_diff` users)

These are **best-effort** today (both wrapped in try/except with fallbacks). Options:
- **Recommended:** re-home on `DocumentRevision` — staleness = `SpecChallengeRun`/snapshot
  `revision_id != Document.current_revision_id` (the exact anchor the `spec-quality-gate-plan`
  and `domain-reasoning-engine-plan` already use); churn = a diff between two
  `DocumentRevision.content_text`. This is *more* correct than diffing the Dolt `issues` table
  and removes the last real Dolt usage.
- **Minimal:** keep the existing timestamp fallback for staleness; let `/spec-churn` return
  `available:false`. Acceptable interim — no Dolt, slightly less signal.

---

## 5. One-time data backfill (local dev only)

Prod has no Dolt data (Dolt isn't running). **But a developer's local Dolt DB may hold real
dependency/event data.** Before deleting the Dolt wiring, if a working local Dolt server
exists and its data matters:
1. Export `dependencies` and `events` from Dolt (`dolt sql -q "SELECT … " --result-format csv`).
2. Map bead ids → Postgres `Issue.id` via `external_ref`.
3. Insert into `issue_dependencies` / `issue_events`.
Provide a one-shot script `scripts/backfill_deps_events.py`; run it once per environment that
has live Dolt data. Skip entirely where Dolt was never populated (the cloud).

---

## 6. Phasing & acceptance criteria

| Phase | Scope | Acceptance criteria |
|---|---|---|
| **P1 — Dependency graph + ready-queue** | `issue_dependencies` table + model + manual SQL; ready-query; re-point `get_ready_tasks`, `add_dependency`, `get_dependencies`, decomposition to write PG edges; cut `GET /beads/queue` to PG. | • Queue is served from Postgres with **real cross-issue blocking** (a blocked issue is excluded until its blocker is closed).<br>• No Dolt call on the queue path.<br>• Decomposition creates `Issue` + `issue_dependencies` in PG.<br>• Existing claim/close tests stay green. |
| **P2 — Activity log** | `issue_events` table + model + manual SQL; re-point `emit_event`/`get_activity_log` + all event emit sites. | • Activity log + work-tree UI sourced from `issue_events`.<br>• Claim/close/blocker each write an `issue_events` row. |
| **P3 — Close/create/dashboards + bridge removal** | Re-point `_gate_and_close_bead` Dolt write, create/decompose, dashboard/specs/releases; **delete** `sync-issues` bridge; drop `update-ac-status` bead-metadata path. | • Full agent loop (queue→claim→work→close) is **Postgres-only end to end**.<br>• `sync-issues` route gone; no behavior depends on it.<br>• AC updates only touch Postgres `AcceptanceCriterion`. |
| **P4 — Staleness/churn re-home** | Move spec-staleness + `/spec-churn` onto `DocumentRevision` (or accept fallbacks); stop populating `AgentRun.dolt_snapshot`. | • Rework diagnostics + staleness work with **no Dolt**.<br>• `/spec-churn` returns real data from revisions, or a documented `available:false`. |
| **P5 — Delete Dolt wiring** | Remove `beads.py` Dolt engine/CLI; remove `dolt` from Dockerfile + `.beads/embeddeddolt` mkdir; remove `"source"` discriminators; final grep sweep. | • `grep -r "dolt_query\|dolt_execute\|get_dolt_engine\|emit_event(" apps/api/app` returns nothing live.<br>• Deployed image has **no** `dolt` binary.<br>• Full pytest suite green against a fresh `provision_schema()` DB. |

Each phase is independently shippable (Dolt being non-functional means no phase regresses prod).

---

## 7. Testing

- Extend the existing suite (`apps/api/tests/`, same real-Postgres/savepoint harness):
  - `test_ready_queue.py` (new): blocked issue hidden until blocker closed; ordering by
    priority then created_at; ready-query correctness.
  - `test_issue_events.py` (new): claim/close/blocker emit the expected `issue_events`.
  - Extend `test_close_*`/`test_claim_gate` to assert the close path writes `Issue.state` in
    Postgres and no longer calls Dolt.
- Run per the `dev-postgres` memory: `createdb gh_projects_test`; `DATABASE_URL=… python -c
  'from app.core.database import provision_schema; provision_schema()'`; `pytest`. Confirm the
  two new tables are created by `provision_schema` (model + manual SQL).
- **Baseline first:** get the current suite green *before* P1 so every phase is measured
  against a known-good baseline.

---

## 8. File-by-file change map

| Area | Path | Change |
|---|---|---|
| Schema | `apps/api/sql/manual/2026-06-23_add_issue_dependencies_and_events.sql` | new — §2 DDL |
| Models | `apps/api/app/models/issue_dependency.py`, `issue_event.py`, `models/__init__.py` | new + register |
| Dependency/queue logic | `apps/api/app/api/beads_api.py` (`:703` queue, `:963-1209` create/dep), `services/beads.py` | re-point to PG |
| Events | `services/beads.py` (`emit_event`,`get_activity_log`), emit sites in `agent.py`, `rework.py`, `run_lifecycle.py` | → `issue_events` |
| Close path | `api/beads_api.py:47-135` `_gate_and_close_bead` | Dolt UPDATE → `Issue.state`; event → PG |
| Bridge | `api/beads_api.py:232-343` `sync_beads_to_issues` | **delete** |
| Staleness/churn | `services/spec_transactions.py`, `api/rework.py`, `models/agent_trace.py:80` | re-home on `DocumentRevision` / stop using snapshot |
| Dolt teardown | `services/beads.py` (engine/CLI), `apps/api/Dockerfile` | remove |
| Backfill (dev) | `scripts/backfill_deps_events.py` | new — §5 |
| Tests | `apps/api/tests/test_ready_queue.py`, `test_issue_events.py`, extend close/claim tests | new |

---

## 9. Open decisions — RESOLVED 2026-06-23 (Marut)
1. **`bd`/Dolt as local-dev tooling** → **RETIRE ENTIRELY.** P5 strips all product Dolt *and*
   a separate cutover (bead `6g0.7`) migrates the team's own task tracking off `bd` onto this
   Postgres app. Overrides the CLAUDE.md `bd` mandate per its explicit-user-instruction clause.
   Keep using `bd` to track this migration until the cutover step.
2. **Queue excludes claimed work?** → **NO** (keep current behavior; claim contention at claim
   time via HTTP 423). **Shipped in P1.**
3. **Staleness/churn** → **RE-HOME on `DocumentRevision`** (not the minimal fallback). Add a
   nullable `agent_runs.spec_revision_id`, populate at the capture sites (`snapshot_for_agent`
   + `run_lifecycle.bind_bead`); staleness = captured `revision_id != Document.current_revision_id`;
   churn = diff two `DocumentRevision.content_text`; stop populating `dolt_snapshot`. (P4)
4. **`external_ref`/`BeadMapping` removal** → **fold into P5.**
5. **Issue `type` column** → **ADD** `issues.type` (task/bug/feature/epic/chore) via an idempotent
   `ADD COLUMN IF NOT EXISTS` manual SQL; decompose/sync/create set it. **Folded into P3.**

### NEW decision surfaced by the P1 audit
6. **`state` (open/closed) vs Dolt `status` (open/in_progress/closed/blocked)** → **ADD a real
   `issues.status` column** (idempotent ALTER manual SQL) and re-point dashboards/board/
   `_bead_column`/`report_blocker` to it. Chosen over deriving from `is_locked` + deps. (P3)
