# The agent loop on an issue — rounds, hand-offs, checks, artifacts, feedback, tracks

**Problem.** Work on one issue is a loop, not a line: code → build (an APK, an image, a preview) →
test → feedback → more code, often several times, mostly done by agents handing off to each other,
with a person at the end. Today an issue is modelled as one pass — one plan, progress comments, a
single claim holder, one hand-off (dev done) — so a second or third round has nowhere to live except
as more comments on the same pile, and the page can't say "round 3: build done, device tests failed,
the coder is on it".

**Goal.** The issue page (`docs/issue-details-redesign.md`) keeps answering *who is on the hook, for
what, and what unblocks the next person* when the work loops. Everything below is additive on the
current tables.

## Decisions

| Date | Decision |
|---|---|
| 2026-11-01 | One **accountable person** per issue; no separate reviewer. Agents hand off to each other freely; only a person accepts a round, closes, sends back, waives. |
| 2026-11-04 | Phases are chosen **per track** (mobile / backend / docs …), a track is a new, workspace-owned dimension (issue `type` = task/bug/feature stays what it is). Repos carry a default track; issues inherit it. |
| 2026-11-04 | **Developers may change an issue's track or edit its phase list directly.** A lead agent may set track/phases on subtasks it creates; agents may not change a chain mid-flight. |
| 2026-11-04 | **Track hierarchy: one level, later.** Schema carries `parent_track_id` from day one; the "extends" behaviour (inherit phases, override by key, roll-ups) ships in phase 2, when a workspace actually has two sibling tracks. No deeper nesting, no multiple parents. Tracks exist for one job — deciding the hand-off chain — not as a taxonomy. |
| 2026-11-04 | **A failed check loops by itself, then asks.** It closes the round and opens the next one back to the implementer; once a workspace's round limit is reached (default 3, Settings › Tracks & phases › Rounds; "never ask" = 0) the accountable person gets a check-in instead: start the next round, or send it back with a note. |
| 2026-11-04 | **Builds live in the Files card** ("Builds & reports" above the input files): kind, build number, round, built from (commit / PR) by whom, size, sha256, who read it and the latest check per kind; a newer build of the same kind supersedes the older one. Fetching a build is logged. |
| 2026-11-04 | **Feedback is its own card under Definition of done.** A send-back's reason becomes a **blocker** item for the next round (the agent's answer to the send-back question addresses it); any open blocker is a Definition of done row. Agents address items with what resolved them; only a person drops a blocker. |
| 2026-11-05 | **Track hierarchy (phase 2) as planned, one level.** A child stores only what differs (changed phases by key, added phases placed after a phase, removed parent phases); phases it inherits keep the parent's order. Setting or clearing a parent, and deleting a parent, never change a track's phases. An issue shows its track as "Mobile › iOS". Roll-ups: a "By track" section on Agents live and a line in the daily digest, each child counted under its parent. |

## 1. Concepts

| Concept | One line |
|---|---|
| **Track** | Which kind of delivery this is (mobile, backend, docs…). Decides the phases. Per workspace; a repo has a default track; an issue has one track. |
| **Phase** | A step in a round with an owner kind (agent role or person) and what it produces (an artifact kind or a check kind). A track lists its phases in order. |
| **Round** | One iteration on an issue (1, 2, 3…). Everything that happens hangs off a round. Opened by the first attempt, a send-back, feedback, a failed check or a spec change. |
| **Hand-off** | "Over to you": from an actor to an agent role / a specific agent / a person, for a phase, about a commit or artifact. The open hand-off is whose turn it is. |
| **Artifact** | A first-class output of a round with provenance: an APK, an IPA, a container image, a preview URL, a test report, a screenshot, a log — built from a commit by an actor, with a build number. |
| **Check** | A verification result as data: kind (unit tests, e2e, device test, lint, manual QA, AC verification), target (artifact or commit), who ran it, pass / fail / error, report, and optionally which acceptance criterion it verifies. |
| **Feedback item** | One review remark with what it's about (artifact, AC, file + line, general), severity, status, the round it was given in and the round + commit that resolved it. |

Subtasks stay for **parallel** decomposition of different work (M5); rounds are for **repeating** the
same work. Spec pinning, file versions, the Team view and progress sinks are unchanged.

## 2. Tracks and phases

### 2.1 Resolution (what phases does this issue have?)

1. the issue's own phase override (`issues.phases`, set by a person — or by a lead agent at subtask
   creation), else
2. the effective phases of the issue's track, else
3. the repo's default track, else
4. the workspace's default track, else
5. built-in fallback: `implement (agent) → review (person)`.

A round **stores the phases in effect when it opens** (`issue_rounds.phases`), so a later change to a
track or template never rewrites a round in progress. Changing an issue's phases mid-round applies
from the current phase forward; completed phases keep their hand-offs, artifacts and checks. The
page shows "customized" next to the rail when (1) is in effect, and every change is an issue event.

### 2.2 Phase definition

```json
{"key": "build", "label": "Build APK", "owner": {"kind": "agent_role", "role": "builder"},
 "produces": {"artifact": "apk"}, "requires": ["implement"], "auto": {"command": "build-android"}}
{"key": "device_test", "label": "Device test", "owner": {"kind": "agent_role", "role": "tester"},
 "produces": {"check": "device_test"}}
{"key": "review", "label": "Review", "owner": {"kind": "person"}}
```

`owner.kind` ∈ `agent_role` (any agent with that role may take it) · `agent` (a named agent) ·
`person` (the accountable person unless a username is given). `produces` is what the done gate and
the next hand-off look for. `auto` (optional) names a workspace command to invoke when the hand-off
is created (M4 triggers) — that is how a builder agent starts without a person relaying.

Examples: **mobile** implement → build APK → device test → review · **backend** implement → CI → review
· **docs** draft → review.

### 2.3 Hierarchy (phase 2)

A track may **extend** one parent. The child starts with the parent's phases and may override a
phase by key (different artifact/owner), insert a phase at a position, or remove one. Settings always
show the child's *effective* list, flattened, with inherited entries marked. Roll-ups (Agents live,
digest, reports) count a child under its parent. One level only; variants beyond that are labels.

## 3. Data model (additive; current head 0170)

| Migration | Tables / columns |
|---|---|
| **0171 tracks** | `tracks` (id, workspace_id, key, label, parent_track_id NULL, is_default, sort) · `phase_templates` (id, track_id, position, key, label, owner JSONB, produces JSONB, requires JSONB, auto JSONB) · `repositories.default_track_id` · `issues.track_id`, `issues.phases` JSONB NULL (override) · backfill: every repo → the workspace default track; every issue → its repo's track |
| **0172 rounds + hand-offs** | `issue_rounds` (id, issue_id, number, phases JSONB, opened_at, opened_by_id, trigger ∈ initial/send_back/feedback/check_failed/spec_change, goal, closed_at, outcome ∈ handed_off/sent_back/accepted/superseded) · `handoffs` (id, round_id, issue_id, phase_key, from_actor_id, to_kind ∈ agent_role/agent/person, to_role, to_user_id, about JSONB {commit, artifact_id, pr}, status ∈ pending/claimed/done/failed, claimed_by_id, claimed_at, done_at, result JSONB, note) · `round_id` NULL on `comments`, `linked_pull_requests`, `linked_commits`, `work_inputs`, `issue_plan_steps` (legacy rows = implicit round 1, created at backfill) |
| **0173 checks** | `checks` (id, issue_id, round_id, phase_key, kind, target JSONB {artifact_id, commit}, run_by_id, run_id, status ∈ pass/fail/error/skipped, summary, report_artifact_id, acceptance_criterion_id NULL, created_at) · `acceptance_criteria.verified_by_check_id` NULL (evidence stays as text for old rows) |
| **0174 artifacts** | extend `artifacts`: `round_id`, `kind` (apk/ipa/image/preview_url/test_report/screenshot/log/other), `built_from` JSONB (commit, pr, inputs = the work_inputs snapshot), `produced_by_id`, `run_id`, `build_number`, `status` ∈ ready/superseded/rejected, `sha256`; `artifact_reads` (like issue_file_reads) |
| **0175 feedback** | `feedback_items` (id, issue_id, round_id, author_id, about JSONB {artifact_id, ac_id, file, line}, body, severity ∈ blocker/should/nit, status ∈ open/addressed/wont_fix/needs_more, addressed_in_round_id, resolved_by JSONB {commit, pr, artifact_id}, created_at, updated_at) · migrate "comment + addressed mark" rows into items (severity `should`) |

### How today's pieces map

| Today | Then |
|---|---|
| claim lock (`is_locked`, `locked_by`) | stays the exclusive-edit guard; **whose turn** = the open hand-off (pending → its target, claimed → its claimant) |
| board status `in_progress` / `waiting` / `dev_done` / `blocked` | derived from the round + hand-offs; kept as a column for lists and the ready queue, written by the loop |
| `mark_dev_done` | = hand off the round's last agent phase to the person (a `review` hand-off); still refused with open questions |
| `send_back` | closes the round as `sent_back` and opens the next one with the reason as its goal + a feedback item |
| `work_inputs` ("built from") | becomes `artifacts.built_from` for builds; PR/commit snapshots unchanged |
| AC `evidence` text | a `check` row linked by `verified_by_check_id`; the done gate reads checks |
| progress / questions / answers | unchanged, now tagged with `round_id` |
| `issue_status_changed` triggers | plus `round_opened`, `handoff_created`, `handoff_claimed`, `artifact_ready`, `check_recorded` (payload has `actor.user_type`; the M4 loop guard applies) |

## 4. The agent protocol

New or changed MCP tools (all mapped in `ros_tools`, governed by roles):

| Tool | Does |
|---|---|
| `get_issue_next` | now returns `round` (number, goal, phases with state) and the open `handoff` — "is the next move mine?" |
| `hand_off(issue, phase?, to?, about?, note?)` | finish my phase and pass the round on: next phase by default; `to` may name an agent or a person; `about` = commit / artifact id |
| `claim_handoff(issue)` | take the pending hand-off addressed to me / my role (replaces `claim_issue` inside a round; `claim_issue` opens round 1 when none exists) |
| `record_artifact(issue, kind, file or url, built_from, build_number?)` | upload / register a build or report for the current round (logged, with provenance) |
| `list_artifacts(issue, round?)` / `read_artifact` | fetch what to test (reads logged, like files) |
| `record_check(issue, kind, target, status, summary, report?, ac?)` | a test / lint / QA result against an artifact or commit |
| `get_feedback` | now returns **feedback items** (with about / severity / status) alongside comments; `address_feedback(item, resolved_by)` replaces `mark_feedback_addressed` |
| `create_subtasks` | items may set `track` and `phases` |

People-only: accept the round (close), send back, waive an AC, change a track or an issue's phases,
force-release a hand-off.

## 5. What the page shows

- **Stage rail** = the issue's phases for the current round, looped: "Round 3 · Implement ✓ → Build APK ● → Device test → Review", with earlier rounds as a strip ("Round 1 sent back · Round 2 sent back").
- **Next up** reads hand-offs: "Round 3 · Build · builder-agent is building an APK from `a1b2c3` (handed off by coder-agent 4m ago)"; a pending hand-off to a role nobody has claimed → "waiting for a builder (any agent with the builder role)".
- **Definition of done** lists checks per AC: "AC-3 · device test on build #12 · pass"; a failing check names the round it should open.
- **Work card** gets a round header; previous rounds collapse to one line each with outcome and goal; the plan is per round (plan version → round).
- **Feedback** becomes a list with severity and status ("3 of 4 addressed · 1 blocker open"); Agents live and the digest count open blockers per track.
- **Settings › Tracks & phases**: the track list, each track's phases (owner, produces, auto command), the workspace default, repo defaults; hierarchy UI in phase 2.
- **Issue page**: track shown with the type; "Customize phases" for people; "customized" marker.

## 6. Order and sizes

| Step | Scope | Size | Done when |
|---|---|---|---|
| **1 Tracks + phases** | 0171, settings page, issue/repo track, resolution + per-issue override, stage rail reads phases (no rounds yet: the rail shows phase 1 as current) | 2–3 days | a mobile issue shows build/device-test phases; a dev can customize one issue; events logged |
| **2 Rounds + hand-offs** | 0172, `hand_off` / `claim_handoff`, round-aware `/next`, Work card round header, send-back opens a round, `mark_dev_done` = review hand-off, triggers + `auto` commands | ~1 week | a coder → builder → tester → person chain runs on the local demo with three agents and the ledger names the right owner at every step |
| **3 Checks** | 0173, `record_check`, done gate from checks, AC link | 2–3 days | AC status comes from a check; a failed check opens the next round with a goal |
| **4 Artifacts** | 0174, `record_artifact` / `list_artifacts`, provenance + logged reads, Files card shows builds | 2–3 days | an APK build #12 shows "built from a1b2c3 by builder-agent", tested by check rows |
| **5 Feedback items** | 0175, `get_feedback` items, `address_feedback`, feedback list UI, migration of addressed marks | 2–3 days | "3 of 4 addressed · 1 blocker" on the page and in `get_feedback` |
| **Phase 2 Hierarchy** | `extends`, override by key, roll-ups, settings UI | 2 days | two sibling tracks share phases without copying |

Each step: tests per acceptance line, full API suite green, screenshots of the page, demo on the local
four-agent setup. Deploy after step 2 at the earliest (nothing before it changes behaviour for
agents).

## 7. Open questions

- **Roles for owner kinds.** `builder` and `tester` don't exist as built-in agent roles yet (developer, program manager, spec writer, reviewer…). Step 1 adds them with narrow allow-lists (record_artifact / record_check + reads).
- **Where builds run.** Atlas records artifacts; it doesn't build. The `auto` command on a phase invokes a workspace command (M4), so the builder agent / CI is whatever that command drives.
- **Parallel phases** (build Android and iOS at once). Not in this plan; model as two phases in sequence first, or two tracks on two subtasks.
- **Round limits.** Should a 5th round require a person to confirm continuing? Leaning yes (a `max_rounds_before_check_in` per workspace, default 3).
