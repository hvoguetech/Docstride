# Agent Task Accountability — Design & Plan

Status: **design** (no code yet). Companion to `spec-quality-gate-plan.md` (the
input-side sibling), `agent-telemetry-hooks.md` (the capture foundation this builds on),
`spec-gate-and-lock-plan.md`, and `rework-diagnostics-plan.md`, under the Context Supply
Chain epic (`cxo`).

## 1. Problem / Goal

A human runs Claude Code (or Cursor, or Devin) against the repo. Work happens — files
change, a PR opens, an issue is "done." But the **session is a black box**: there is no
durable record of **which** agent took **which** task, no verifiable answer to **is it
actually done**, and no way to tell a finished task from an abandoned one. The agent
quits, the terminal closes, and the only trace left is whatever the human remembers to
type into a tracker.

A normal tracker (Jira/Linear) does **not** fix this, because a **human maintains it** —
so the board lies. The card says `in_progress` because someone dragged it there three days
ago; nobody dragged it to `done` when the agent finished; the "evidence" field is a
paragraph a human wrote, not a verified artifact. The board is a *story about* the work, not
a *record of* the work.

**Goal:** a system of record where (a) the board is **auto-fed from the agent's real
session** (hooks/telemetry, `agent-telemetry-hooks.md`), so it reflects reality without
anyone maintaining it, and (b) **"done" is gated on evidence**, not a dragged card — a task
cannot close until its acceptance criteria are met **with evidence attached**, the same
back-door gate the lock plan already enforces (`gate_checker.py:292`).

This is the **output-side counterpart** to the spec-quality gate (`spec-quality-gate-plan.md`):

| | **Spec quality gate (input side)** | **Task accountability (this plan, output side)** |
|---|---|---|
| Question | *Is what the agent picks up worth implementing?* | *Which task did it pick up, is it verifiably done, by whom, with what evidence?* |
| Gate point | before `agent_ready` / claim | at claim (binding) and at close (evidence) |
| Lies it kills | contradictory specs sailing to codegen | a board nobody maintains; a "done" nobody verified |

Together they make agent work **trustworthy and visible end-to-end**: the spec gate proves
the input is sound; this proves the output is real, attributed, and finished.

### The differentiator (stated plainly)

> The board reflects reality **without anyone maintaining it** (it is fed from the session
> itself), and "done" **cannot be faked by moving a card** (close is evidence-gated).
> Neither raw agent tools (no record at all) nor trackers (human-maintained, so they lie)
> give you both.

### Why not just use Jira / Linear?

| Capability needed | Jira | Linear |
|---|---|---|
| Board auto-fed from the agent's real session (no human upkeep) | ❌ human-maintained | ❌ human-maintained |
| Bind a *running session* to a task (who is on it **right now**) | ❌ (no agent-run concept) | ❌ |
| Block "done" on **evidence**, not a status drag | ❌ (status is a field a human sets) | ❌ |
| Detect a *dead* session still holding a task | ❌ | ❌ |
| Per-step tool-call timeline as the audit trail | ❌ | ❌ |
| One chain: claim → work → AC-evidence → gated close → audit | ❌ (spans the tracker + the agent's terminal) | ❌ |

The tracker models a *card a human moves*. We model a *session a machine emits*. That is a
different primitive, and it is the layer this platform owns — even when the work item is
federated to a tracker (the agent reports to **this platform**, never to the board).

### Honest scope statement

Mirroring the spec-quality doc's determinism boundary, we draw the line precisely. **Today,
end-to-end accountability is:**

- **REAL for Claude Code** — the capture seam is Claude-Code-hook-shaped and works
  (`telemetry.sh:1`, `telemetry.py:35`); no other tool is captured.
- **SEMI-AUTOMATIC on task-binding** — a run is bound to a task **only if the agent
  voluntarily claims** (`claim_issue`, `agent.py:546`); an agent that works without claiming
  produces a run with **no task** (an *orphan run*).
- **PRESENCE-LEVEL on evidence** — "done" requires a non-empty evidence **string**, never a
  **validated** artifact (`gate_checker.py:337`); any text passes.

We do **not** claim "solved for all tools," and we do **not** claim "verified done." This
plan is the path from there — Claude-only, voluntary-bind, presence-evidence — to
**auto-bound, evidence-validated, multi-tool**. What is real, what is soft, and what is
missing is **surfaced, never hidden.**

## 2. What exists today (credit the real machinery)

All symbols below are verified in-repo. The accountability spine already exists for one tool
(Claude Code), end to end:

```
 Claude Code hook (PostToolUse, SessionEnd, …)
        │  .claude/hooks/telemetry.sh  (inert unless CLAUDE_TRACE_URL set, always exits 0)
        ▼
 POST /telemetry/event   ── correlated by session_id ──▶  ingest_event (telemetry.py:127)
        │                                                        │
        │  SessionStart                                          │ tool/prompt events
        ▼                                                        ▼
  open_run (run_lifecycle.py:49)  ── ONE AgentRun/session, idempotent ──▶ AgentTraceEvent rows
        │                                                        (append-only timeline, transcript-reconciled)
        │  (binding is a SEPARATE step — NOT on this path)
        ▼
  claim_issue (agent.py:546)  ──▶ bind_bead (run_lifecycle.py:95) ──▶ RunBead
        │   sets Issue.is_locked (agent.py:610)                       (captures model, git_branch,
        │   captures git_branch/git_commit/cwd (agent.py:640-650)      git_commit, cwd; Dolt HEAD snapshot)
        ▼
  run_stream.publish_fleet (run_stream.py:88)  ──▶  live fleet view (fleet.py:118)
        │
        ▼
  close: GateChecker AC-at-close gate (gate_checker.py:292)  🔒 cannot close until every AC met-with-evidence
        │
        └─ report_blocker (agent.py:750) ──▶ reroute_specs_to_rework (agent.py:678) 🔓 needs_rework, releases the claim
```

- **Capture** — `telemetry.sh:1` forwards Claude Code hook JSON to `POST /telemetry/event`;
  `ingest_event` (`telemetry.py:127`) dispatches by `hook_event_name`, writing `AgentRun`
  (`agent_trace.py:43`) + `AgentTraceEvent` (`agent_trace.py:117`) rows correlated by
  `session_id`. (See `agent-telemetry-hooks.md` for the install.)
- **One run per session** — `open_run` (`run_lifecycle.py:49`) is idempotent per
  `session_id`; a session is exactly one `AgentRun`.
- **Which task** — `claim_issue` (`agent.py:546`) calls `bind_bead` (`run_lifecycle.py:95`),
  creating a `RunBead` (`agent_trace.py:172`) that links the run to the bead and **captures
  `model`, `git_branch`, `git_commit`, `cwd`** (`agent.py:640-650`) — so "which task" is the
  claimed bead bound to a live run.
- **Live fleet** — `publish_fleet` (`run_stream.py:88`) fans run lifecycle frames to a global
  topic; `_fleet_snapshot` (`fleet.py:118`) renders who is on what right now.
- **Is it done** — on close into a `CLOSE_STATE`, `GateChecker.check_transition`
  (`gate_checker.py:27`) always applies `_check_all_acceptance_criteria_met`
  (`gate_checker.py:292`): every AC must be `met` with a non-empty `.evidence` string.
- **Bad spec? bounce it** — `report_blocker` (`agent.py:750`) calls
  `reroute_specs_to_rework` (`agent.py:678`): the bead goes to `needs_rework` and the claim
  lock is released (`agent.py:724`).
- **Audit** — `emit_event` (`beads.py:134`) appends `run_started` / `run_completed` /
  blocker / close events to the Dolt activity log (best-effort, never blocks).

So **two of the three accountability questions already have machinery**: "which task" (the
claimed bead bound to a live run) and "is it done" (an AC-at-close gate). The rest of this
plan closes the **seams** where that machinery is voluntary, presence-level, or
Claude-only.

## 3. The three seams to close

The accountability promise — *auto-bound board, evidence-gated done, every tool covered* —
has exactly three gaps. Each gets its own treatment below: the **current state** (grounded),
the **gap**, the **design**, and an honest **"until this lands"** line.

### 3.1 Seam 1 — Multi-tool coverage

**Current state.** Capture is **Claude-Code-hook-shaped**, end to end. `telemetry.sh:22-31`
branches on Claude Code's `hook_event_name` values (`SessionEnd`/`Stop`/`SubagentStop`) and
reads its `transcript_path`; the ingest model `HookEvent` (`telemetry.py:35`) is documented
as a *mirror of the Claude Code hook stdin payload*, with Claude-Code-named fields
(`session_id`, `hook_event_name`, `tool_name`/`tool_input`, `prompt`, `source`, `reason`);
`ingest_event` (`telemetry.py:127`) dispatches on those exact event-name strings; transcript
backfill (`ingest_transcript`, `runs.py:201`) assumes the Claude Code transcript JSONL
format. Pydantic `extra='allow'` tolerates unknown keys, but **there is no
provider-neutral envelope or adapter** — a non-Claude tool would have to hand-fabricate this
exact schema. **Verdict: not generic.**

**Gap.** Cursor, Devin, and CI agents emit nothing this seam understands, so they are
**black boxes**: no `AgentRun`, no timeline, no fleet presence, no accountability at all.

**Design.** A **tool-agnostic ingest contract** that normalizes any source into the **same**
`AgentRun`/`RunBead`/`AgentTraceEvent` model, plus **per-tool adapters** that translate into
it. The stable envelope (a `/telemetry/event`-style schema, **distinct from `HookEvent`**):

```
agent_event            # provider-neutral envelope; adapters translate INTO this
  session_id           # correlation key — one AgentRun per session_id (unchanged contract)
  actor                # who: the human/service identity behind the session
  tool                 # claude_code | cursor | devin | cli   (NEW: which agent tool)
  lifecycle            # session_start | session_end | step | error   (normalized verbs,
                       # NOT Claude's hook_event_name strings)
  tool_io              # { name, input, result }  (nullable — see scope decision §11)
  git                  # { branch, commit, cwd }  (the binding signal §3.2 leans on)
  ts                   # event time
```

| Adapter | Source signal | Translates to | Notes |
|---|---|---|---|
| **Claude Code** (today) | hook stdin (`telemetry.sh`) | `HookEvent` → envelope | keep `HookEvent` as the one adapter that already exists; map it onto the envelope |
| **Cursor** | editor extension events | envelope | extension posts on session start/stop + tool/edit steps |
| **Devin** | webhook | envelope | Devin run lifecycle → `session_start`/`session_end`; less per-step IO |
| **Generic CLI / git wrapper** | a wrapper around any agent CLI | envelope | the **universal fallback** — captures lifecycle + git context for *any* tool, even one with no integration |

The generic CLI/git wrapper is the floor: even a tool we have never heard of becomes
**lifecycle-visible and git-bound** by running it under the wrapper.

> **Until this lands:** any tool **without an adapter stays a black box.** Coverage is
> exactly the set of tools with an adapter — Claude Code today, and no more. We do not claim
> "all tools"; we claim "every tool we have written an adapter for, normalized into one
> model."

### 3.2 Seam 2 — Claim-before-work binding

**Current state.** Binding is **voluntary**, not enforced. `bind_bead`
(`run_lifecycle.py:95`) — the **only** code that writes a `RunBead` — is called from exactly
**one** place: `claim_issue` (`agent.py:650`). The telemetry ingest path **never** binds:
`ingest_event` calls `open_run` for `SessionStart` (`telemetry.py:137`) and for **any** other
event (`telemetry.py:207`), and `open_run` (`run_lifecycle.py:49`) creates an `AgentRun` with
`issue_id`/`bead_external_ref` **NULL** and **zero `RunBead` rows**. So a session that fires
tool-use hooks but **never calls `/agent/claim-issue`** yields a fully-populated run +
timeline **with no task linkage**. The lock check in `claim_issue` (`agent.py:565`) only stops
a *second* agent from claiming an already-locked issue — it does **nothing** to force the
*first* agent to claim before working. **Verdict: claim-before-work is voluntary; an unbound
run is a first-class, producible state.**

**Gap.** Session-captured ≠ task-known. Activity with no `RunBead` is **activity with no
task** — the board cannot show it, accountability cannot attribute it.

**Design.** Make binding **automatic from signals** rather than voluntary, and surface what
slips through:

1. **Branch → bead at run open.** `claim_issue` already captures `git_branch`
   (`agent.py:640-650`); the convention (`bead-id` embedded in the branch name) lets us
   **derive the bead at `open_run`** even when the agent skips the claim. The same convention
   the rest of the platform uses for branch↔issue mapping.
2. **A `SessionStart`/`PreToolUse` hook that auto-resolves or prompts.** On session start,
   resolve the branch → bead and **auto-`bind_bead`**; if it can't resolve, **prompt to
   claim** before the first tool call. `PreToolUse` currently **opens/attaches the run**
   (`telemetry.py:207`) but **skips writing a timeline event** (`telemetry.py:220-222`) — so
   the run already exists at `PreToolUse`, which is exactly the hook point for the
   hard-enforce option.
3. **Orphan-run detection.** A run with zero `RunBead` rows is queryable today; surface it on
   the fleet view (§6) as a **visibility gap to reconcile** — "this session did work against
   no task."

**Decision to flag (§11):** **hard-enforce** (block tool use until claimed) vs **soft**
(warn + auto-bind from branch). Hard-enforce maximizes accountability but adds friction and
can wedge a legitimate exploratory session; soft never blocks but tolerates a window of
unbound activity.

> **Until this lands:** binding is **the agent's choice.** An agent that works without
> claiming produces a run with **no task**, and the board cannot attribute that work. We
> reconcile orphans after the fact; we do not yet prevent them.

### 3.3 Seam 3 — Evidence verification

**Current state.** "Done" checks evidence **presence**, not **validity**. The AC-at-close
gate `_check_all_acceptance_criteria_met` (`gate_checker.py:292`) computes `missing_evidence`
as `met` ACs whose evidence fails `not (ac.evidence or '').strip()` (`gate_checker.py:337`) —
it blocks **only** when the evidence **string is empty/whitespace**. Any non-empty string
passes: the gate **never** fetches the URL, **never** confirms a PR/CI link resolves,
**never** runs or inspects a test. `waived` ACs require no evidence at all. The write-side
mirror `update_ac_status_on_bead` (`agent.py:847`) 422s only when evidence is falsy for
`met`/`waived`; the Dolt close door `_gate_and_close_bead` (`beads_api.py:47`) reuses the
**identical** checker (`beads_api.py:77`). **Verdict: presence, not validity — the literal
text `"done"` satisfies the gate.**

**Gap.** "Evidence-gated done" currently means "a human (or agent) typed *something* in the
evidence box." That is better than a dragged card, but it is **not** verified done.

**Design.** **Tiered evidence verification** — raise the floor one tier at a time:

| Tier | Name | What it asserts | Cost | Today? |
|---|---|---|---|---|
| **T0** | Present | evidence string is non-empty | trivial | ✅ shipped (`gate_checker.py:337`) |
| **T1** | Well-formed / reachable | the URL parses, resolves, and points at the **right repo** | cheap (HTTP HEAD) | ❌ |
| **T2** | Validated | the PR is **merged** / CI is **green** / the referenced test **exists and passed** | medium (API calls) | ❌ |
| **T3** | Human attestation | a **named human** signs that the evidence is real | a human's time | ❌ (top tier) |

Reuse the **multi-verifier `document_verifications` pattern**: agents **and** humans may
verify, each verification carries an authority tier, and **an agent cannot override another
verifier**. Only a **human attestation sets the top authority tier** — exactly the
`accountability-sits-with-humans` posture from `spec-gate-and-lock-plan.md` §5. The precedent
is already in the codebase: AC-`waived` is human-only (`agent.py:865`), and **verify already
follows this exact posture** — agents *may* verify (`verify_document`, `documents.py:474`),
with the verifier tagged `agent` or `human` (`documents.py:495`), but **only a HUMAN
verification anchors the top authority tier** (`Document.verified_by_human`). An agent's
T1/T2 verification is real and useful, but it **ranks below** a human T3 attestation and can
never silence one.

> **Until this lands:** today is **T0** — *presence of a string, never validity.* Raising
> the floor to T1 (reachable) and then T2 (CI/PR-validated) is the work; T3 (human
> attestation) sits above all of it. We do not claim a closed task's evidence is *correct* —
> only that it is *present*, and (per tier) increasingly *checked*.

## 4. Abandoned / stuck runs

**Current state — the honest finding.** A clean `SessionEnd` **closes the run but does NOT
release the issue lock**, and a **dead** session (no `SessionEnd` ever delivered) leaves
**both** the run `running` and the issue **locked forever**:

1. **Run close.** `SessionEnd` → `close_by_session` (`telemetry.py:153`) → `close_run`
   (`run_lifecycle.py:154`), which sets **only** `AgentRun.status`/`ended_at` and emits bead
   events. `run_lifecycle.py` touches **no `Issue` lock field anywhere**.
2. **Lock release.** The claim-lock set in `claim_issue` (`agent.py:610-613`) is cleared
   **only** by deliberate actions: the holder closing the issue via REST, `report_blocker` /
   `reroute_specs_to_rework` (`agent.py:724`), explicit unlock, or owner/admin
   `force_release_lock` (`fleet.py:212`, clearing the fields at `fleet.py:253-256`).
   `SessionEnd` is **not** one of them — so **even a clean SessionEnd leaves the issue
   locked.**
3. **Dead session.** If the agent process dies and the `SessionEnd` hook never fires,
   `close_by_session` is never called: the `AgentRun` stays `running` **indefinitely** and
   the issue stays `is_locked=True` **forever**. There is **no reaper, scheduler, cron, or
   TTL job** (verified by grep — none exists). `RUN_STATUSES` (`agent_trace.py:31`) has no
   `abandoned`/`timed_out` state. The 4h `STUCK_LOCK_TTL_SECS` (`fleet.py:46`) is
   **detection only**: `_fleet_snapshot` (`fleet.py:147`) merely **labels** such locks
   `stuck` and counts them (`fleet.py:154`) — **nothing consumes the TTL to expire a lock.**

**Verdict: a dead session can leave a task locked forever; the sole recovery is the manual,
RBAC-gated `POST /fleet/force-release-lock`.**

**Design — a reconciliation job + a human release.**

- **Detect** stale `running` runs (no `AgentTraceEvent` past a TTL) → transition the run to
  a new terminal state **`abandoned`** (add to `RUN_STATUSES`; `aborted` already exists but
  is only reachable by an explicit close call, so abandonment needs its own verb).
- **Surface** abandoned runs and their held locks on the fleet view (§6), alongside the
  existing `stuck` labeling.
- **Propose** lock release — but **force-unlock stays human-only** (accountability): the
  system **flags**, a human **releases** (or a **configured auto-release policy** does, per
  the §11 decision). The release path is the existing `force_release_lock` (`fleet.py:212`),
  not a new back door.
- A **reconciliation job** runs the detection on an interval (the first background worker in
  `apps/api` — none exists today).

> **Honesty note (implementation):** the `STUCK_LOCK_TTL_SECS` threshold (`fleet.py:46`) is
> a **display label**, not an expiry. Until the reconciliation job lands, "stuck" is a word
> on a dashboard and nothing more — the lock persists until a **human** clicks force-release.
> We surface the stuck lock; we do not (yet) reclaim it.

## 5. Run / task lifecycle state model

Two state machines, **deliberately decoupled** — the run lifecycle (telemetry-written) and
the task lock (claim/close-written). Conflating them is the bug behind §4.

**Run states** — `RUN_STATUSES = ('running','completed','failed','aborted')`
(`agent_trace.py:31`), plain strings, validated at the API layer, no DB enum. This plan adds
**`abandoned`** (§4).

| State | Meaning | Set by | Auto-reachable? |
|---|---|---|---|
| `running` | session open, events streaming | `open_run` (`run_lifecycle.py:49`), default | yes (any event) |
| `completed` | session ended cleanly | `close_run`/`close_by_session` on `SessionEnd` (`telemetry.py:153`) | yes |
| `failed` | session ended in error | explicit `close_run(status='failed')` | no |
| `aborted` | explicitly aborted | `POST /runs/{id}/close` with status | no |
| **`abandoned`** *(new)* | no events past TTL; process likely died | **reconciliation job** (§4) | **yes (new)** |

**Run ↔ task linkage** — `RunBead` (`agent_trace.py:172`), many-per-run. Written **only** by
`bind_bead` (`run_lifecycle.py:95`) from **only** `claim_issue` (`agent.py:650`). A run with
**zero** `RunBead` rows is the **orphan run** of §3.2.

**Task lock** — `Issue.is_locked / locked_by_id / locked_at / lock_reason`. **Set** by
`claim_issue` (`agent.py:610-613`); **cleared** only by deliberate human/agent actions
(§4). **Never** touched by run close — that decoupling is *why* a clean `SessionEnd` still
leaves a lock.

**Who writes what (the mapping):**

| # | Transition | From → To | Who / what | Touches the lock? |
|---|---|---|---|---|
| 1 | open run | ∅ → `running` | telemetry / `open_run` | no |
| 2 | bind task | unbound → bound (`RunBead`) | `claim_issue` → `bind_bead` | **sets** `is_locked` |
| 3 | clean end | `running` → `completed` | `SessionEnd` → `close_by_session` | **no** (lock persists — §4) |
| 4 | bounce spec | bound → `needs_rework` | `report_blocker` → `reroute_specs_to_rework` | **releases** |
| 5 | gated close | bound → closed/done | holder via REST close + `GateChecker` | **releases** (REST path only) |
| 6 | abandon | `running` → `abandoned` | **reconciliation job** (new) | **flags**; human releases |

The single most load-bearing fact: **run close and lock release are separate concerns.**
The run is a *session* fact; the lock is a *task ownership* fact. Step 3 closes the run and
**does not** release the lock — by design, but §4 reconciliation is what stops that from
stranding a task forever.

## 6. Live fleet / observability surface

**Current state.** `_fleet_snapshot` (`fleet.py:118`) builds the live "now" view: every
`status='running'` `AgentRun` + its issue/lock state, with `lock_age` and a `stuck` flag at
4h (`fleet.py:147`). `publish_fleet` (`run_stream.py:88`) streams lifecycle frames
(`run_opened`/`run_closed`/`lock_released`) to the global topic.

**Design — what a human sees at a glance:**

- **Who is on what** — running runs, each bound to its bead (via `RunBead`), with actor,
  `tool` (§3.1), model, and branch/commit (`agent.py:640-650`).
- **For how long** — `run_age` / `lock_age` (`fleet.py:146`).
- **Blocked vs progressing** — last event recency; a `report_blocker` bounce vs steady
  tool-call flow.
- **AC / evidence status** — per bound task, how many ACs are `met`-with-evidence and at
  which verification tier (§3.3).
- **Orphan runs** — runs with **zero `RunBead`** (§3.2), flagged as unattributed activity.
- **Abandoned / stuck runs** — runs past the TTL (§4) holding a lock, with the
  **propose-release** affordance (human-gated).

> **Honesty note (implementation):** the `run_stream` broker is **single-worker only**
> (`run_stream.py:23-26`): under `gunicorn -w N` or multi-replica deploys, an SSE client
> pinned to worker A will **not** see events ingested on worker B. The **live** fleet stream
> is correct only on the documented single-uvicorn-worker deployment; the **snapshot**
> (`_fleet_snapshot`, a DB read) is always correct because it queries Postgres directly. We
> rely on the snapshot for truth and the stream for liveness — and say so.

## 7. Accountability boundary (accountability-sits-with-humans)

Same guiding principle as `spec-gate-and-lock-plan.md` §5: **agents and humans work hand in
hand, but accountability sits with humans.** The test: if an action *executes or reports*
work, an agent may do it; if it *assigns responsibility, releases work, or attests truth*, a
human must.

| Action | Allowed actor | Enforced at |
|---|---|---|
| Claim / auto-bind a task, stream tool events | agent **or** human | `claim_issue` (`agent.py:546`) |
| Update AC status with evidence, `report_blocker` | agent **or** human | `update_ac_status_on_bead` (`agent.py:847`), `report_blocker` (`agent.py:750`) |
| **Agent-tier** evidence verify (T1/T2) | agent **or** human | new (§3.3) — ranks **below** human attestation |
| **Force-unlock** an abandoned/stuck task | **human only** | `force_release_lock` (`fleet.py:212`, owner/admin RBAC) |
| **Waive** an AC | **human only** | inline `user_type == 'agent'` guard (`agent.py:865`; also `documents.py:1706`) |
| **Human attestation (T3)** of evidence | **human only** | new (§3.3) — sets the **top** authority tier |
| **Close authority** / final sign-off | **human only** | the human-only approve actions (`_require_human`, `documents.py:1806`) |

Enforced with the existing `user_type == 'agent'` checks (`agent.py:865`) and the
`_require_human` helper (`documents.py:1806`). The defining rule, restated for the record:
**an agent verification can never override a human attestation**, and **an agent can never
force-unlock a task** — those two acts *assign responsibility*, so they sit with humans.

## 8. Governance / integration

This feature **composes** the existing machinery (`agent-telemetry-hooks.md`,
`spec-gate-and-lock-plan.md`) rather than adding a parallel one. All symbols below are
verified in-repo.

### Reuse as-is

- **Ingest + run lifecycle** — `ingest_event` (`telemetry.py:127`), `open_run`
  (`run_lifecycle.py:49`), `close_run`/`close_by_session` (`run_lifecycle.py:137`,`154`).
- **Binding** — `bind_bead` (`run_lifecycle.py:95`); `RunBead` (`agent_trace.py:172`);
  `claim_issue` setting the lock + capturing git context (`agent.py:610-613`,`640-650`).
- **The AC-at-close gate** — `GateChecker.check_transition` (`gate_checker.py:27`) →
  `_check_all_acceptance_criteria_met` (`gate_checker.py:292`); the Dolt close door
  `_gate_and_close_bead` (`beads_api.py:47`).
- **Blocker loop** — `report_blocker` (`agent.py:750`) → `reroute_specs_to_rework`
  (`agent.py:678`), releasing the lock (`agent.py:724`).
- **Fleet + recovery** — `_fleet_snapshot` (`fleet.py:118`), `STUCK_LOCK_TTL_SECS`
  (`fleet.py:46`), `force_release_lock` (`fleet.py:212`); `publish_fleet`
  (`run_stream.py:88`).
- **Audit** — `emit_event` (`beads.py:134`) writing the Dolt activity log.

### New (small)

1. **Provider-neutral `agent_event` envelope + adapter layer** (§3.1) — the Cursor/Devin/CLI
   adapters translate **into** the existing `AgentRun`/`RunBead`/`AgentTraceEvent` model;
   `HookEvent` (`telemetry.py:35`) becomes the first adapter, not the only schema.
2. **Branch → bead auto-bind** (§3.2) — call `bind_bead` from `open_run` (or a
   `SessionStart`/`PreToolUse` hook) when the branch resolves; **orphan-run** query for
   zero-`RunBead` runs.
3. **`abandoned` run state + reconciliation job** (§4) — add to `RUN_STATUSES`
   (`agent_trace.py:31`); the **first** background worker in `apps/api`, detecting stale
   `running` runs and **flagging** their locks (release stays `force_release_lock`).
4. **Tiered evidence verification** (§3.3) — T1 reachability / T2 CI-PR checks layered above
   the existing presence test (`gate_checker.py:337`), reusing the multi-verifier
   `document_verifications` pattern with human-only T3 attestation.
5. **Accountability dashboard** (§9 P4) — fleet snapshot + orphan/abandoned/evidence-tier
   rollups + reporting metrics.

> **Honesty note (implementation):** the Dolt audit via `emit_event` (`beads.py:134`) is
> **best-effort and never blocks** its callers; and the AC gate reads the **Postgres**
> `AcceptanceCriterion` table as truth, so ACs stored **only** in Dolt bead metadata
> (`update_ac_status_on_bead` path 2) are **not seen** by the Postgres close gate unless
> mirrored — a dual-store reconciliation seam this plan inherits and does not fully close.
> The **blocking** accountability is the synchronous AC gate; the audit log is advisory.

## 9. Phased plan

Each phase ships standalone value; we harden what we already have for the one tool we already
support before reaching for new tools.

| Phase | Scope | Why now |
|---|---|---|
| **P1 — Harden binding** | branch → bead **auto-bind** at run open + `SessionStart`/`PreToolUse` resolve; **orphan-run** detection on the fleet view; `abandoned` run state + **reconciliation job** flagging stuck locks (§3.2, §4) | **Value now, Claude Code only, no new tools.** Closes the two seams that strand accountability today — unbound runs and locked-forever tasks — using machinery that already captures (`telemetry.py`) and already locks (`agent.py:610`). |
| **P2 — Evidence tiers** | **T1** reachable (URL resolves, right repo) → **T2** CI/PR-validated (PR merged / CI green / test exists+passed), layered over the existing presence gate (§3.3) | Raises "done" from *a string is present* to *the artifact is real* — the single biggest jump in trustworthiness, and it reuses the AC gate (`gate_checker.py:292`) we already enforce. |
| **P3 — Multi-tool adapters** | provider-neutral ingest contract + **Cursor / Devin / generic-CLI** adapters into the same model (§3.1) | Extends accountability beyond Claude Code only **after** binding and evidence are sound — so a newly-captured tool inherits a system that already binds and verifies, instead of more black boxes. |
| **P4 — Unified dashboard + reporting** | accountability dashboard (§6) + metrics: **lead time, completion rate, abandonment rate, evidence-validity rate** | Turns the now-trustworthy record into management signal — *which tasks thrash, which sessions abandon, which "done"s are validated* — the output-side analogue of `rework-diagnostics-plan.md`. |

## 10. Federation fit

Runs, bindings, the evidence tiers, the fleet, and the locks are **native to this
platform**. The work item may still live in (and sync to) Jira/Linear, and the audit lands in
the Dolt activity log (`emit_event`, `beads.py:134`). The agent reports its session to **this
platform** — claim, AC-evidence, blocker, close — never to the tracker. So accountability
holds regardless of where the issue of record lives: the board this plan feeds is the **one
fed from the session itself**, and the tracker is a downstream mirror, not the source.

## 11. Open decisions (human-owned)

1. **Hard-enforce vs soft claim-before-work.** Block tool use until claimed (max
   accountability, max friction, can wedge exploratory sessions) **or** warn + auto-bind from
   branch (never blocks, tolerates an unbound window)? (§3.2)
2. **Evidence verification depth.** Stop at **T1 reachable**, or require **T2 CI-green / PR-
   merged** before a task can close? Deeper = more trustworthy "done," but couples the close
   gate to CI/SCM availability. (§3.3)
3. **Which non-Claude-Code tool first** — **Cursor** (editor integration, rich per-step IO),
   **Devin** (webhook, lifecycle-only), or the **generic CLI fallback** (universal, lowest
   fidelity)? (§3.1)
4. **Abandoned-run policy.** **Auto-release** the lock after the TTL (no human stuck waiting)
   **or** **always human-released** (force-unlock stays an accountable human act)? A
   configurable per-repo policy is the likely answer. (§4)
5. **Scope of cross-tool telemetry.** Capture **full tool-IO** for every tool, or
   **lifecycle-only** where the tool exposes less (Devin, generic CLI)? Non-Claude tools
   expose less than Claude Code's hook stream, so the envelope's `tool_io` is nullable
   (§3.1) — confirm the minimum viable per tool at build time.

## 12. Acceptance criteria (feature-level)

- A session that works under a branch matching the convention is **auto-bound** to its bead
  at run open — a `RunBead` exists even when the agent never called `claim_issue` (binding
  enforced from signal, not voluntary).
- A run with **zero `RunBead`** rows is surfaced on the fleet view as an **orphan run**;
  unattributed activity is **visible, never silent**.
- A `running` run with no events past the TTL is transitioned to **`abandoned`** and its held
  lock is **flagged** on the fleet view; the lock is **released only by a human**
  (`force_release_lock`) or a **configured auto-release policy** — never silently by run
  close.
- A task **cannot close** while any AC is not `met`-with-evidence (the existing gate,
  `gate_checker.py:292`); at **P2**, evidence whose URL does **not resolve** (T1) — or whose
  PR is **not merged** / CI **not green** (T2) — **blocks** the close.
- An **agent** evidence verification can **never** override a **human attestation** (T3); an
  **agent** can **never** force-unlock a task (accountability sits with humans).
- A non-Claude-Code tool with an adapter (§3.1) produces the **same** `AgentRun`/`RunBead`/
  timeline as Claude Code; a tool **without** an adapter is honestly **absent** from the
  board, not silently mis-attributed.
- The full chain (which agent → which task → tool timeline → AC-evidence at a named tier →
  gated close → audit) is **reconstructable from one system** — the board reflects reality
  without anyone maintaining it, and "done" cannot be set by moving a card.