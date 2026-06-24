# Atlas Completion Plan — From Execution Tracker to System of Record

> **Status:** Planning (no code written yet). Source: PRD "Atlas — The System of Record for Autonomous Work"
> vs. the current codebase, verified by two adversarial audit workflows (gap analysis + completion design),
> June 2026.
>
> **Decided architecture fork:** Goal is a **parent entity above Release** (a single strategic Goal can own
> multiple Releases). See §3.

---

## 1. Verdict — what we have vs. what Atlas needs

The product today is a strong, real **execution substrate**: an issue/spec tracker with a dependency DAG,
ready-queue, transition gates, AgentRun telemetry, acceptance-criteria governance, human-only spec approval,
and rework diagnostics. Its spine is `Spec/Document → Issue (work item) → AgentRun (execution) → closed Issue`.

The PRD is a **goal → outcome accountability system of record** whose spine is
`Goal → Initiative → Work Item → Decision → Outcome`, where *humans own goals, agents own execution, Atlas owns
accountability for business results.* We model the **middle** (work) and the **doing** (runs); the PRD also needs
the **top** (Goal/Initiative), the **why-record** (Decision ledger), and the **bottom** (measured Outcome).

Against the PRD's 10 MVP features:

### HAVE (substantially)
- **Work-graph backbone (F3):** real `IssueDependency` DAG (blocks/related/parent) with cycle detection,
  release-scoped ready-queue (`services/issue_graph.py`), and a backend work-tree (`GET /agent/work-tree`).
  Genuine graph machinery — but Issue→Issue, not Goal→Work→Outcome.
- **Blocked Work tile (F10):** fully built and surfaced twice (`beads_dashboard` `stats.blocked`, fleet
  `_blocked_bead_count`); `Issue.status` has a first-class `blocked` value. Only needs portfolio re-scoping.

### PARTIAL (building blocks exist; not in the PRD's form)
- **Generation provenance (F2):** Created-By (`Issue.author_id`) + Timestamp are real; **Reason** is only a
  free-text `IssueEvent`; **Evidence** is absent.
- **Visual lineage graph (F3):** a backend work-tree exists but is rooted at an Issue and renders as an indented
  HTML list (`BeadsWorkTree`); no graph viz, no Goal root, no Outcome leaves.
- **Work attribution (F5):** Creator / Executor / Reviewer / Approver exist as **four unjoined subsystems**, and
  Approver isn't even stored (`Issue` has `closed_at` but no `closed_by_id`).
- **Per-agent reputation (F8):** rich rework signals exist (`attempt_count`, `distinct_agents`, `reopen_count`,
  repeated-failure detection) but keyed **per-issue**, never aggregated per agent.
- **Agent cost (F9):** `AgentRun.total_tokens` is computed and exposed; `AgentRun.total_cost` is a **dormant
  schema-only column** (never written/read); no token→USD pricing.
- **Exec tiles (F10):** Active-Autonomous-Tasks and Agent-Workforce are derivable but not computed.

### MISSING (no first-class concept)
- **Goal** entity (human-owned, success metric, budget, constraints, timeline).
- **Initiative** as a goal-linked tier (Group/Project are organizational only).
- **Decision** entity / Decision Ledger (only a `ContextType.decision` document tag).
- **Outcome** entity (only `AgentRun.outcome` free text).
- **Agent Registry** (agents are ad-hoc `agent_name` strings + generic `User` rows).
- **Trust Score / Trust Level** and per-agent reputation aggregates.
- **Human Approval Policies (F6):** no risk/cost tiers, no manager/executive routing; RBAC is flat.
- **Business outcome metrics (F9):** revenue / cost-saved / time-saved / defects-prevented — zero fields anywhere.
- **Contributor attribution split** (weighted % credit per outcome).
- **Analytics/metrics endpoints + Executive Dashboard (F9/F10)** and an **Escalation** concept.

**Biggest structural gap:** the entire accountability spine — no Goal anchor on top, no measured Outcome on the
bottom, no Decision ledger linking them — gates 7 of 10 features. Everything we persist lives in the execution
middle.

---

## 2. Telemetry foundation (the execution substrate already in place)

Before the spine work, name what already exists: a **complete, working Claude Code telemetry pipeline** — the
execution substrate every Atlas stream below builds on. (Mapped end-to-end, June 2026.)

**Pipeline:** Claude Code hooks → `.claude/hooks/telemetry.sh` POSTs each event to `${CLAUDE_TRACE_URL}/event` →
`telemetry.py` dispatches by `hook_event_name` → `AgentRun` + `AgentTraceEvent` rows in Postgres (payloads >2 KB
and the raw transcript offload to MinIO) → on `SessionEnd`, `runs.py ingest_transcript` backfills the authoritative
timeline and sums `total_tokens` → an in-process asyncio broker (`run_stream.py`) streams events over SSE to the run
inspector and the fleet board.

- **Hook events captured:** `SessionStart`, `PostToolUse`, `UserPromptSubmit`, `Stop`, `SubagentStop`,
  `SessionEnd` (`PreToolUse` dropped).
- **Run↔bead correlation:** `POST /agent/claim-issue` passes `session_id` and `bind_bead`s the run to its issue
  (`RunBead`; denormalized onto `AgentRun.issue_id`), capturing `spec_revision_id`.
- **Captured:** run envelope (agent_name, model, git branch/commit, cwd, status, started/ended, outcome), tool
  calls (live), user prompts, assistant prose/thinking (transcript only), per-event + per-run token usage,
  sub-agent nesting (`parent_event_id`), human annotations.
- **Surfaced (UI):** live **fleet board** (running agents, lock-staleness/stuck, force-release), per-run **event
  timeline** with per-tool bodies + lazy blobs + sub-agent tree + annotations + client-side replay, run header
  (tokens/duration/outcome/beads), and a **two-run diff** with files-touched.

**Activation + integrity gaps to fix (feed the streams + quick-wins below):**
- **Hooks now wired (2026-06-24)** — `.claude/settings.json` registers the full telemetry suite (`SessionStart` +
  `telemetry.sh`, `PostToolUse`, `Stop`, `SubagentStop`, `SessionEnd`) alongside `bd prime`; `telemetry.sh` stays
  **inert until `CLAUDE_TRACE_URL` is exported** (see `.claude/telemetry.env.example`), so capture is safe-off
  until a developer opts in. *Was quick-win #8 — done.*
- **`total_cost` dormant** — column defined (`agent_trace.py:92`), never written/read; no token→USD pricing.
  → quick-win #4 / Stream D.
- **`total_tokens` is transcript-only and over-counts** — written only by transcript ingest (a hook-only run with
  no transcript stays 0); `_extract_tokens` assigns the whole assistant-message usage to *every* content block, so
  multi-block turns multiply-count. → quick-win #9.
- **`token_counter.py` (tiktoken) not wired to telemetry** — only feeds the context-budget subsystem; the two token
  systems are disconnected.
- **Per-event timing dormant** — `started_at`/`duration_ms` columns render but no ingest path writes them (the
  parser extracts timestamps then drops them).
- **Captured-but-not-surfaced** — `GET /runs/{id}/outcome` (linked PRs + CI/merge + bead close reason) is fully
  built but no frontend fetches it; `git_branch`/`commit`/`cwd` are served but unrendered; the raw transcript has
  no viewer.
- **Plumbing** — no event-level dedup on `POST /event` (`seq` is a read-then-insert race); single-process SSE
  broker (multi-worker needs Redis / Postgres LISTEN-NOTIFY); `EVENT_TYPES` declares `subagent`/`context_snapshot`
  that are never produced.

**Ties to the streams below:** `AgentRun` + `RunBead` are what **Stream D** (agent registry) attaches to and what
its reputation rollup re-groups *by agent*; **Stream G** (exec dashboard) reuses `fleet._age_seconds` /
`STUCK_LOCK_TTL_SECS` (stuck-lock escalations) and `_blocked_bead_count` (Blocked Work tile) directly; **quick-win
#4** + **Stream D** add the `model_prices` table and compute `total_cost` at every `total_tokens` write-point.

---

## 3. The spine mapping (the unlock)

The PRD spine is **already present structurally** as `Release → Milestone → Issue`. Confirmed against the models:
`Release` has `state`/`target_date`/`released_at`; both `Issue.release_id` and `Milestone.release_id` exist, so the
roll-up `Issue → Milestone → Release` is live today.

**Decision (taken):** add a thin **Goal parent above Release**, so one strategic Goal (e.g. *"Launch Fiber
Broadband / 5000 customers / Sep 30"*) can own several sequential or parallel Releases. This is fuller PRD fidelity
than collapsing Goal into a single Release, and it makes the work-graph, goal-driven generation, and business-impact
tile goal-rooted rather than release-rooted.

### Revised 5-rung spine

```
Goal  (NEW table)
  └─ Release      (Initiative tier — releases.goal_id → goals.id)
       └─ Milestone   (phase / sub-grouping, optional, unchanged)
            └─ Issue   (Work Item — unchanged structurally)
                 ├─ Decision   (attaches to any rung: goal/release/milestone/issue)
                 └─ Outcome     (terminal measurement; rolls up to Goal)
```

| PRD node | Implementation | Net-new? |
|---|---|---|
| **Goal** | **NEW `goals` table** (success_metric, budget, constraints, owner_id, target_date, state) | **NEW** |
| **Initiative** | **`Release`** + one column `goal_id` (nullable FK → goals) | extend (ALTER) |
| *(phase)* | **`Milestone`** — unchanged | reuse as-is |
| **Work Item** | **`Issue`** + `closed_by_id`, `created_via`/`generation_reason`/`generation_evidence` | extend (ALTER) |
| **Decision** | **NEW `decisions` table** | **NEW** |
| **Outcome** | **NEW `outcomes` table** | **NEW** |
| **Agent registry** | **NEW `agents` table** (+ `agent_runs.agent_id`) | **NEW** |

Net-new tables: `goals`, `decisions`, `outcomes`, `agents`, plus support tables `model_prices`,
`approval_policies`, `approval_requests`. Everything else is column-adds + rollup queries + UI on existing entities.

### Migration discipline (two load-bearing repo rules)
1. **New tables come free** via `provision_schema()` → `create_all()`. **New columns on existing tables
   (releases, issues, agent_runs) must go through a dated `apps/api/sql/manual/*.sql` `ALTER TABLE ... ADD COLUMN
   IF NOT EXISTS` file** (sorting after the latest existing file, e.g. `2026-06-27_*`) **and** a matching
   SQLAlchemy `Column` on the model. `create_all()` never ALTERs a pre-existing table — this is the documented F16
   500 footgun (`2026-06-17_add_f16_context_and_lock_columns.sql` is the template).
2. **Status-like fields stay lowercase `VARCHAR` + a module-level tuple** (never SQLAlchemy `Enum`). `Enum`
   persists the **uppercase member name** (`releases.state` stores `'PLANNED'`, `issues.state` stores `'CLOSED'`),
   which silently breaks the lowercase `Issue.status` comparisons the board/dashboard rely on. Follow the
   `ISSUE_STATUSES` / `RUN_STATUSES` precedent.

Money uses `Numeric` (per `AgentRun.total_cost`); structured fields use `JSONB` (per `documents.derived_from`).

---

## 4. Phase 1 — the spine foundation (schema floor)

### NEW `goals` table (Goal tier)
| Column | Type | Notes |
|---|---|---|
| `id` | UUID PK | default uuid4 |
| `repository_id` | UUID FK repositories ON DELETE CASCADE | nullable, indexed (scope) |
| `workspace_id` | UUID FK workspaces ON DELETE SET NULL | nullable, indexed |
| `name` | VARCHAR(255) NOT NULL | indexed |
| `description` | TEXT | nullable |
| `success_metric` | TEXT | the Goal's definition of done / target metric statement |
| `budget` | NUMERIC(18,4) | nullable; `Numeric` not float |
| `budget_currency` | VARCHAR(3) | ISO-4217 (e.g. 'USD'); paired with budget |
| `constraints` | JSONB | structured guardrails / non-goals |
| `owner_id` | UUID FK users | the **human accountable** for the Goal (accountability anchor) |
| `state` | VARCHAR(20) NOT NULL DEFAULT 'active' | `GOAL_STATES = (active, achieved, abandoned, on_hold)`; lowercase varchar |
| `target_date` | TIMESTAMPTZ | nullable (the deadline, e.g. 'Sep 30') |
| `created_at` / `updated_at` | TIMESTAMPTZ | server_default now() / onupdate now() |

Health (`on_track` / `at_risk`) is **derived**, not stored (e.g. `target_date` passed AND `state != achieved`).

### ALTER `releases` (Release becomes the Initiative tier)
Via dated manual SQL file + matching `Column`:
- `goal_id UUID REFERENCES goals(id) ON DELETE SET NULL` — nullable, indexed, so existing releases backfill clean.

*(The Goal-level fields — success_metric / budget / constraints / owner — live on `goals`, **not** on `releases`.
This is the difference from the in-place draft.)*

### NEW `decisions` table (Decision ledger)
| Column | Type | Notes |
|---|---|---|
| `id` | UUID PK | |
| `decision` | TEXT NOT NULL | the choice statement |
| `reason` | TEXT | rationale (nullable) |
| `confidence` | NUMERIC(5,4) | 0..1 (nullable) |
| `evidence` | JSONB | structured links/quotes/artifact refs (nullable) |
| `status` | VARCHAR(20) NOT NULL DEFAULT 'proposed' | `DECISION_STATUSES = (proposed, approved, rejected, superseded)` |
| `made_by_id` | UUID FK users ON DELETE SET NULL | author (human or agent) |
| `superseded_by_id` | UUID self-FK decisions ON DELETE SET NULL | the newer Decision that replaced this |
| `goal_id` | UUID FK goals ON DELETE SET NULL | Goal attachment (nullable) |
| `release_id` | UUID FK releases ON DELETE SET NULL | Initiative attachment (nullable) |
| `milestone_id` | UUID FK milestones ON DELETE SET NULL | phase attachment (nullable) |
| `issue_id` | UUID FK issues ON DELETE CASCADE | Work Item attachment (nullable) |
| `repository_id` | UUID FK repositories ON DELETE CASCADE | scoping for `ensure_repo_access` (nullable) |
| `approved_by_id` | UUID FK users ON DELETE SET NULL | **human** who approved/rejected |
| `approved_at` | TIMESTAMPTZ | nullable |
| `created_at` / `updated_at` | TIMESTAMPTZ | |

"At least one parent" enforced at the API layer (not a CHECK), keeping create_all/backfill permissive.

### NEW `outcomes` table (terminal measurement)
| Column | Type | Notes |
|---|---|---|
| `id` | UUID PK | |
| `goal_id` | UUID FK goals ON DELETE CASCADE | **primary roll-up anchor** (an outcome is meaningless without its goal) |
| `release_id` | UUID FK releases ON DELETE SET NULL | finer attribution (nullable) |
| `milestone_id` | UUID FK milestones ON DELETE SET NULL | finer attribution (nullable) |
| `issue_id` | UUID FK issues ON DELETE SET NULL | the Work Item that produced it (SET NULL — outcome survives issue deletion) |
| `repository_id` | UUID FK repositories ON DELETE CASCADE | scoping (nullable) |
| `metric_type` | VARCHAR(30) NOT NULL | `OUTCOME_METRIC_TYPES = (revenue, cost_saved, time_saved, defects_prevented, custom)` |
| `value` | NUMERIC(18,4) NOT NULL | measured amount |
| `unit` | VARCHAR(20) | 'USD' / 'hours' / 'count' (required when `metric_type='custom'`) |
| `window_start` / `window_end` | TIMESTAMPTZ | measurement window (nullable) |
| `source` | VARCHAR(255) | provenance of the number (nullable) |
| `recorded_by_id` | UUID FK users ON DELETE SET NULL | **human** who recorded it |
| `created_at` | TIMESTAMPTZ | |

**Accountability:** an agent may **propose** a Decision (`status='proposed'`) and surface candidate metrics;
only a **human** may approve/reject/supersede a Decision (`approved_by_id`) or record an Outcome
(`recorded_by_id`). `goals.owner_id` is the single accountable human. Enforced at the API/service layer; the model
stays permissive so backfills/sync don't break.

---

## 5. Per-stream specs

Seven streams. Effort: S/M/L/XL. "Reuses" cites the existing machinery each builds on.

### Stream A — Spine foundation *(effort M, depends on nothing)*
The §4 schema. Delivers a migrated DB where `goals` / `decisions` / `outcomes` auto-create via `create_all()`,
`releases.goal_id` is added via dated SQL, and every later stream can reference a Goal owner, a Decision row, and
an Outcome row. No UI. **Model import order matters:** register `Outcome` after `AgentRun`/`Release` so FK targets
exist at `create_all` time.

### Stream B — Complete the Work Graph (F3) *(effort M, soft-depends on A for Outcome leaves)*
**Approach:** a `build_goal_graph()` service emits flat `{nodes[], edges[]}` by walking **existing** edges —
`Goal → Releases (goals_id) → Milestones (release_id) → Issues (milestone_id / release_id) → child Issues
(type='parent' IssueDependency) → Outcome leaves`. Reuse `issue_graph.get_children` (correct child direction —
don't reimplement), `get_dependencies` for the `blocks` overlay, and `agent.py get_work_tree`'s visited-set +
depth-cap as the traversal template.
- **Endpoints:** `GET /repos/{owner}/{repo}/goals/{goalId}/graph` (root at Goal); plus the release-scoped
  `GET .../releases/{releaseId}/graph` as a sub-view. `POST /repos/{owner}/{repo}/issues/{number}/outcomes`
  (agent may create `verified=false`; only a human sets `verified=true`). `GET .../issues/{number}/outcomes`.
- **UI:** a **Graph tab on the existing Goal/Release detail page** (no new route); a dependency-light in-house SVG
  Sugiyama/dagre layout (no new npm dep), nodes colored by kind, status from **lowercase `Issue.status`** (not
  `state.value`), edges styled by kind (`contains` solid, `blocks` dashed-red), click → `/issues/{number}`.
- **Incremental:** renders meaningfully with just Goal+Release+Milestone+Issue before any Outcome exists.
- **Risks:** de-dup the two Release→Issue paths (prefer milestone path; per-issue seen-set across both passes to
  avoid diamond double-emission); a closed Issue with no verified Outcome renders as a distinct "unverified" leaf so
  the board can't lie that work is done; cap rendered breadth for large trees.
- **Reuses:** `issue_graph.py`, `agent.py get_work_tree` + `get_repository_or_404`/`ensure_repo_access`, the
  existing structural FKs, `decompose`'s parent-edge writer, the releases detail page palette.

### Stream C — Complete Work Attribution (F5) *(effort M, depends on nothing)*
**Approach:** unify the four disjoint facts behind one resolver + one endpoint, and add the single missing FK.
- **ALTER `issues`:** `closed_by_id UUID REFERENCES users(id)` (nullable) via dated SQL + matching Column +
  idempotent backfill from the **latest** `'closed'` `IssueEvent` actor (correlated `max(created_at)` subquery).
- **Resolver:** `services/attribution.py::get_attribution(db, issue)` joins **Creator** = `Issue.author_id`,
  **Executor(s)** = `AgentRun` via `RunBead.issue_id` (fallback to assignees), **Reviewer(s)** = `DocumentReview`
  by `issue_id` OR via linked spec docs (`issue_document_table`), **Approver** = `closed_by_id` (fallback to the
  `'closed'` event actor). Dedup reviewers by review id, executors by user_id then agent_name.
- **Endpoint:** `GET /repos/{owner}/{repo}/issues/{number}/attribution` → `{creator, executors[], reviewers[],
  approver}`, each with `{role, user_id, username, user_type, agent_name, timestamp, is_accountable}`.
- **UI:** replace the **mocked** author on the issue page with the real creator; add an `AttributionStrip` sidebar
  (modeled on `BeadsWorkTree`) showing all four roles with a human-vs-agent badge and an "accountable" shield on
  the human approver.
- **Bug fix folded in:** the REST `issues.update_issue` close path silently omits `closed_at` **and** the lowercase
  `status` column (only the beads path sets them). Stamping `closed_by_id` here must also set `closed_at` +
  `status='closed'` on the open→closed edge. Clear `closed_by_id` on every reopen edge.
- **Accountability:** `closed_by_id` is stamped **only with a human** — an agent close leaves Approver
  unattributed (`is_accountable=false`), never crediting a human who didn't approve.

### Stream D — Agent Registry + Reputation/Trust + Cost (F4 + F8 + F9-cost) *(effort L, no hard deps)*
- **NEW `agents` table:** `id`, `workspace_id`, `name` (join key, unique per workspace), `role`, `owner_id` (human
  accountable), `user_id` (link to the `User(user_type='agent')` row), `capabilities` JSONB, `trust_level`
  VARCHAR DEFAULT 'untrusted' (`untrusted/limited/trusted/autonomous`, **human-set**), `status` VARCHAR
  (`active/paused/retired`), timestamps.
- **NEW `model_prices` table:** `model` (unique), `input_per_1k`, `output_per_1k`, `blended_per_1k` (Numeric(12,6)),
  `effective_from`. Seeded idempotently with current Claude model rows.
- **ALTER `agent_runs`:** `agent_id UUID REFERENCES agents(id) ON DELETE SET NULL` (indexed) via dated SQL.
  `total_cost` already exists (dormant) — no ALTER for cost, just start populating it.
- **Backfill:** one Agent per distinct `(workspace, agent_name)`; stamp `run.agent_id` (idempotent
  `POST /agents/backfill` mirrors the SQL so it works after a DB restore too).
- **Reputation service:** re-group the **same** `rework.py` signals (via `run_beads`, `distinct_agents`, reopen/
  blocker counts) **by agent** into tasks_generated/completed, success_rate, acceptance_rate, rework_rate, avg_cost,
  and a derived `trust_score`. Keep it reading `run_beads` exactly like rework so the UIs never disagree.
- **Cost:** compute `total_cost` from `model_prices × total_tokens` at **every** point `total_tokens` is finalized
  (`run_lifecycle.close_run`, `runs.py` ingest, `telemetry.py` SessionEnd; recompute on re-ingest). `total_tokens`
  is undifferentiated, so fall back to `blended_per_1k` — documented as an approximation, not billing-grade.
- **Endpoints:** `GET /agents` (directory, tenant-scoped via `_accessible_repo_ids`), `GET /agents/{id}`
  (profile + rollup + recent runs), `PATCH /agents/{id}` (**human-only**, owner/admin: `trust_level`/`status`/`role`/
  `owner_id`/`capabilities` — never stats), `POST /agents/backfill`, `GET /agents/{id}/cost`.
- **UI:** `/agents` directory + `/agents/[id]` profile (reuse the fleet `SummaryStat` pattern), an `Agents` nav item,
  a `Workforce` stat on the fleet strip, a human-only trust dialog.
- **Accountability:** stats + `trust_score` are computed/read-only; `trust_level` is the human override — **separate
  columns** so recompute never clobbers the human decision. `acceptance_rate` has no direct signal — define it from a
  proxy (completed runs whose issue wasn't reopened / had no CHANGES_REQUESTED) and label it as such, or scope out.

### Stream E — Autonomous Work Generation: provenance + goal-driven generation + risk/research types (F2) *(effort L, depends on A + D, degrades gracefully)*
- **ALTER `issues`** (dated SQL): `created_via VARCHAR(20) NOT NULL DEFAULT 'human'` (`{human, agent, decompose,
  spec, goal_plan}`, indexed `ix_issues_created_via`), `generation_reason TEXT`, `generation_evidence JSONB`
  (`{source_spec_id, source_section_id, parent_issue_id, goal_id, decision_id, spec_revision_id, model, ...}`).
- **Stamp all creation paths:** REST `create_issue`='human'/'agent', beads `create`='agent', `decompose`='decompose'
  (reason defaults to "Decomposed from #N"), spec `generate-issues`='spec'.
- **Extend `ISSUE_TYPES`** with `risk` and `research` — the column is already `VARCHAR(20)`, **no migration**; update
  the one tuple and **audit every coercion point** (`beads_api.create_bead` `type if in ISSUE_TYPES else 'task'`,
  decompose, spec-gen, the frontend type dropdown).
- **NEW endpoint:** `POST /repos/{owner}/{repo}/goals/{goalId}/generate-plan` — an agent analyzes a **Goal** and
  persists a plan of work items across releases/milestones, each `created_via='goal_plan'` with per-item
  reason+evidence, reusing the `decompose` persistence loop + `issue_graph.add_dependency` for the sequential
  `blocks` chain, recording a `'created'` event per item and (when A+D have landed) one **Decision** capturing
  "why this plan" + the planning agent identity. Mounted on a new lightweight `goals_router`.
- **UI:** a Provenance panel on the issue page (created-via badge + reason + evidence disclosure); a "Generate plan"
  action + generated-issue list on the Goal detail page; an optional `origin` filter chip on board/list.
- **Accountability:** provenance is descriptive metadata an agent freely writes; it confers **no** close/release
  authority. The Goal owner is human; a human reviews/owns the generated plan before the queue drains (issues land
  open/unclaimed; no spec is auto-moved to agent_ready).

### Stream F — Human Approval Policies (F6) *(effort L, depends on cost rollup → after D)*
- **NEW `approval_policies` table:** `repository_id`/`workspace_id` scope, `subject_type` (issue/release), `tier`
  (low/medium/high), `required_approver_role` (auto/manager/executive), optional `to_state`, `enabled`.
- **NEW `approval_requests` table:** `subject_type`+`subject_id` (polymorphic, no hard FK), `requested_to_state`,
  `tier`, `required_approver_role`, `state` (pending/approved/rejected/auto_approved), `requested_by_id`,
  `approver_id`, `reason`, timestamps.
- **Enforcement:** append an approval check as the **last** step in `GateChecker.check_transition` (after condition
  gates, so humans never approve work that can't transition), returning an `approval_required` blocker that rides
  the **existing 409-blocker** flow in `issues.update_issue` — zero new enforcement plumbing. Tier derives from
  `Issue.priority` + the per-issue cost rollup (sum of linked `AgentRun.total_cost`); low=auto (system-recorded,
  no human), medium=manager, high=executive.
- **Roles:** add Casbin `manager` + `executive` (seeded idempotently via guarded `add_policy` on startup, since
  default seeding only runs when `get_policy()` is empty — existing deployments need backfill).
- **Endpoints:** policy CRUD + `/tiers` metadata; `GET /approval-requests?state=pending` (inbox scoped to the
  caller's role); `POST .../approve` and `.../reject` (**human-only** via `_require_human` **and** role-bound);
  `check-transition` extended to surface the blocker. Approve re-emits the transition scoped to
  `(subject_id, requested_to_state)` and marks the request consumed.
- **UI:** an `/approvals` inbox (modeled on `/reviews`), a policy editor under settings/gates, an approval-pending
  state on the issue transition control, and an "approval requested" notification.
- **Accountability:** tier computation + request creation are automatic; the approve/reject **release** decision is
  human-only and role-bound. Keep "no policy matched" (no approval) distinct from explicit low/auto (records an
  audit row).

### Stream G — Analytics / Executive Dashboard / Escalations (F9 + F10) *(effort L, sequences LAST)*
- **NO new tables.** A workspace-scoped `/metrics` router with three endpoints.
- `GET /workspaces/{slug}/metrics/exec` — the 6 tiles in one payload: `goals{total,on_track,at_risk,...}`,
  `autonomous_tasks_created{window_count}`, `agent_workforce{size,by_status}`, `business_impact{outcome_count,
  total_value,unit}`, `escalations{count,by_source}`, `blocked_work{count}`. Each tile is **feature-detected**
  (try/except) so a missing upstream yields an empty tile, **never a 500** — do not fake values.
- `GET .../metrics/escalations` — a **computed union** (no Escalation table): blocked issues (lowercase status),
  stuck claim-locks (reuse `fleet._age_seconds`/`STUCK_LOCK_TTL_SECS`), recent blocker `IssueEvent`s, and pending
  `ApprovalRequest`s (if that table exists). Dedup by issue.
- `GET .../metrics/throughput` — completion-time (`closed_at - created_at` p50/p90) + contributor-split (closing
  actor's `User.user_type`), on a separate endpoint so the heavy query doesn't slow the tile strip.
- **UI:** a new `/exec` route composing the tiles (reuse the fleet `SummaryStat` card); **rewrite the broken home
  page** (`apps/web/app/(app)/page.tsx` still imports the dead `@/lib/dolt` and hardcodes `alice/demo-project`) to
  redirect to `/exec` resolving the workspace from the current user (with a zero-workspace empty-state) — removes the
  last `@/lib/dolt` importer.
- **Scoping trap:** `fleet._accessible_repo_ids` is cross-workspace — **intersect** with the single workspace's
  `repo_ids` or it over-counts. Goals health is derived, not a stored column. Blocked Work re-scopes the existing
  count (assert it matches `fleet._blocked_bead_count` over the same repos).
- **Accountability:** all reads are open to agents+humans (metrics assign no responsibility); every **action** from
  an escalation row stays human-gated by existing guards. If escalation-acknowledge is added later, the ack-write
  must carry `_require_human`.

---

## 6. Completion approach for the PARTIALS (summary)

| Partial | Concrete approach | Extends |
|---|---|---|
| **Work Graph (F3)** | `build_goal_graph()` over existing FK edges → `{nodes,edges}` → `GET /goals/{id}/graph` → in-house SVG **Graph tab** on the Goal/Release page. Renders before Outcomes exist. | `issue_graph.py`, `get_work_tree`, structural FKs, releases page |
| **Work Attribution (F5)** | Add `Issue.closed_by_id` + `get_attribution()` resolver joining all four roles → `GET /issues/{n}/attribution` → AttributionStrip sidebar; fix the REST close `closed_at`/`status` bug. | `author_id`, `AgentRun`/`RunBead`, `DocumentReview`, both close paths |
| **Generation provenance (F2)** | Add `created_via`/`generation_reason`/`generation_evidence` to Issue, stamped by all four creation paths; extend `ISSUE_TYPES` (`risk`/`research`, no migration); `POST /goals/{id}/generate-plan`. | the 4 creation paths, `ISSUE_TYPES`, decompose loop |
| **Agent reputation (F8)** | `agents` table; rollup service re-grouping `rework.py` signals **by agent**; derived `trust_score` (human `trust_level` separate). | `rework.py`, `RunBead`, `AgentRun` |
| **Agent cost (F9)** | `model_prices` table; populate the dormant `total_cost` at the existing `total_tokens` write-points. | `AgentRun.total_cost`, `close_run`/ingest |
| **Active-Autonomous-Tasks tile (F10)** | count Issues `created_via='agent'` in a window. | provenance column |
| **Agent-Workforce tile (F10)** | count from the `agents` registry. | agents table |

---

## 7. Phased roadmap

| Phase | Streams | Delivers |
|---|---|---|
| **1 — Spine foundation** | A | Migrated DB: `goals` + `releases.goal_id` + `decisions` + `outcomes`. Every later stream can reference Goal/Decision/Outcome. Depends on nothing — starts day one. |
| **2 — Identity & attribution** (parallel, overlaps P1) | D, C | Agent registry + cost + reputation + `/agents` UI; unified Work Attribution + the close-bug fix + AttributionStrip. Every issue shows real Creator/Executor/Reviewer/Approver; every agent has a profile with cost + trust. |
| **3 — Generation & visualization** | E, B | Provenance on every issue; goal-driven `generate-plan`; `risk`/`research` types; the Work Graph as a real visual. First phase a user can **see and drive** the lineage end-to-end. |
| **4 — Governance & exec view** | F, G | Risk/cost-tiered approval routing on the gate machinery; the Executive Dashboard (6 tiles) + escalations; broken home page rewritten. |

---

## 8. Critical path

```
Phase 1 (outcomes table + goals + releases.goal_id)
   → Phase 2 Agent Registry (agents + agent_id + total_cost populated)
      → Phase 4 Approvals (tier derivation NEEDS the per-issue cost rollup)
      → Phase 4 Exec dashboard (5 of 6 tiles need upstream columns/tables)
```

- **Business Impact** tile needs `outcomes` (P1). **Active Autonomous Tasks** needs `created_via` (P3).
  **Agent Workforce** needs `agents` (P2). **Escalations**' pending-approval source needs `approval_requests` (P4).
- The tightest serial coupling is **cost → approvals → exec**.
- **Off the critical path** (ship early for value): Work Attribution (only adds `closed_by_id`) and the
  Goal+Release+Milestone+Issue rendering of the Work Graph (renders without Outcomes).

---

## 9. Quick wins (ship now, independent)

1. **Fix the broken home page** — it imports the dead `@/lib/dolt` and hardcodes `doltQuery('alice','demo-project')`.
   Rewrite as a redirect resolving the workspace from the current user. Removes the last dead-module importer.
2. **Extend `ISSUE_TYPES`** with `risk` + `research` — column is already `VARCHAR(20)`, **no migration**; update the
   tuple + audit the coercion at `beads_api.create_bead` and the frontend dropdown.
3. **Add `Issue.closed_by_id` + fix the REST close bug** — `issues.update_issue` closes without setting `closed_at`/
   `status` (a live correctness bug the dashboard/board/rework trip over). Dated ALTER + the triad fix.
4. **Populate the dormant `agent_runs.total_cost`** — column exists, `total_tokens` already summed; add `model_prices`
   + a cost multiply at the existing close/ingest points. No ALTER for cost.
5. **Ship the Work Graph tab with just Goal/Release/Milestone/Issue** (no Outcomes) — renders off existing FKs,
   replacing the indented HTML list immediately.
6. **Replace the mocked issue-page author** with the real `Issue.author_id` Creator — near-one-line, needs no
   `/attribution` endpoint.
7. **Rescope the fleet Blocked tile to the workspace** — `_blocked_bead_count` already exists; intersect with one
   workspace's `repo_ids` for an early Blocked Work tile with zero upstream deps.
8. **✅ Done (2026-06-24) — telemetry hooks wired in `.claude/settings.json`** — the full suite (`SessionStart` +
   `telemetry.sh`, `PostToolUse`, `Stop`, `SubagentStop`, `SessionEnd`) is registered alongside `bd prime`, still
   env-guarded (`telemetry.sh` is a no-op until `CLAUDE_TRACE_URL` is set; template at `.claude/telemetry.env.example`).
   Per-run capture now flows the moment a developer opts in — no backend change.
9. **✅ Done (2026-06-24) — `total_tokens` over-count fixed** — `transcript_parser._parse_assistant` now attributes
   a turn's `usage` to a single event (the turn's first block) instead of every block, so `ingest_transcript`'s
   per-event sum yields the true per-turn total. Multi-block turns (thinking + text + tool_use) no longer
   multiply-count. Self-test updated.

---

## 10. Open decisions & notes

- **`goals.owner_id` ON DELETE:** plain FK (deleting an owner with open Goals fails until reassigned — accountability
  anchor) vs. `SET NULL` (lower-friction parity with `documents.verified_by_id`). State the choice in the SQL comment.
- **`decisions.confidence`:** `Numeric(5,4)` (exact) chosen over `DOUBLE PRECISION` (parity with
  `documents.confidence`); pick one for cross-consistency.
- **`acceptance_rate`:** no direct human-accept signal exists — define from a proxy and label it, or scope out.
- **`total_cost` is approximate** (undifferentiated `total_tokens` → `blended_per_1k`), not billing-grade.
- **Decisions are polymorphic** (goal/release/milestone/issue) — normally pin the lowest known rung; "≥1 parent"
  enforced at the API layer.
- The Goal-parent decision means the **Work Graph, generate-plan, and Goals tile are goal-rooted** (`/goals/{id}/...`),
  not release-rooted.

---

*Generated from the PRD gap analysis + completion-design audits. No code has been written; this is the plan of record.*
