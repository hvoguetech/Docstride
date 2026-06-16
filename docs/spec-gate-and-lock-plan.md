# Spec Readiness Gate & Lock — Plan

**Status:** Proposed
**Owner:** TBD
**Tracker:** `nhi.13` (feature under the Agent Trace & Inspector epic)
**Date:** 2026-06-14

---

## 1. Problem

Product managers hand off half-baked PRDs. Agents can't generate working code from
an under-specified spec, so engineers are pulled in to review and repair the spec,
producing a long, ad-hoc back-and-forth (today: Slack threads, comments, re-reads).
There is **no accountability** for a spec being "agent-ready" before work flows
downstream, and **nothing stops** an agent from starting on an inadequate spec.

**Goal:** make "agent-ready" an *enforced* state, owned by named humans, with a hard
stop (a lock) preventing agents from consuming un-ready specs — and turn the
back-and-forth into a measured, auditable loop.

### Why not just do this in Jira / Linear?

| Capability needed | Jira | Linear |
|---|---|---|
| Block a transition on conditions | ⚠️ Partial (workflow validators/approvals, field-based, admin-heavy, often needs apps) | ❌ No transition validators |
| Acceptance criteria w/ evidence as first-class | ❌ | ❌ |
| Spec section with its own readiness status | ❌ (specs live in Confluence/Notion) | ❌ |
| Lock so an agent can't start until a gate passes | ❌ (no agent-claim concept) | ❌ |
| Lock the spec *content* once approved | ❌ (spec isn't in the tracker) | ❌ |
| Single audit chain PM→eng→agent→evidence | ❌ (spans 3 systems) | ❌ |

The gate and lock must be **spec-aware** and **agent-aware**, and the spec content
itself lives outside the tracker. Neither tool can model this. It is the layer this
platform owns — even when the work item is federated to Jira/Linear (the agent asks
*this platform* "can I start?", never the tracker).

---

## 2. Key insight: two coupled state machines

- **Implementation lifecycle** (exists today): `SpecSection.status`
  `not_started → in_progress → implemented → reviewed`. **Agent-owned.** Tracks build progress.
- **Spec readiness lifecycle** (this plan): a new `readiness` dimension on the spec.
  **Human-owned.** Gates whether an agent may begin.

The **lock** is the seam between them: an agent cannot enter the implementation
lifecycle until the readiness lifecycle reaches `agent_ready` and the spec is locked.

---

## 3. Spec readiness lifecycle

```
        ┌─────────┐  submit_for_review   ┌────────────┐
        │  DRAFT  │ ───────(PM)─────────▶│ IN_REVIEW  │
        │  (PM)   │◀──resume_editing(PM)─│ (Engineer) │
        └─────────┘         ▲            └────────────┘
             ▲              │             │        │
             │       ┌──────────────┐     │        │ approve (Engineer)
             │       │ NEEDS_REWORK │◀────┘        │  🔒 lock + snapshot
             │       └──────────────┘ request_changes        ▼
             │              ▲                        ┌─────────────────┐
             │              │ report_blocker (Agent) │  AGENT_READY 🔒 │
             │              │  🔓 unlock + reroute    │ (locked/frozen) │
             │              │                        └─────────────────┘
             │              │                                 │ claim (Agent)
             │              │                                 │  🔒 claim-lock issue
             │              │                                 ▼
             │              │                        ┌─────────────────┐
             └──────────────┴────────────────────────│   IN_PROGRESS   │
                                                      │ (Agent working) │
                                                      └─────────────────┘
                                                               │ complete (Agent)
                                                               │  pre_close_check
                                                               ▼
                                                          ┌─────────┐
                                                          │  DONE   │
                                                          └─────────┘
```

### States
| State | Meaning | Editable by | Agent claimable |
|---|---|---|---|
| `draft` | PM authoring | PM | No |
| `in_review` | Submitted; engineer reviewing | (frozen for PM) | No |
| `needs_rework` | Rejected / bounced back | PM (after `resume_editing`) | No |
| `agent_ready` 🔒 | Approved + locked/frozen | nobody (locked) | **Yes** |
| `in_progress` | Agent claimed and working | nobody (locked) | (claimed) |
| `done` | Complete, ACs met w/ evidence | nobody | — |

### Transitions
| # | Event | From → To | Who | Gate check | Side-effects |
|---|---|---|---|---|---|
| 1 | `submit_for_review` | draft → in_review | PM | `has_acceptance_criteria` (every section ≥1 AC) · `reviewer_assigned` · non-empty content | notify reviewer |
| 2 | `request_changes` | in_review → needs_rework | Engineer | — (rejection) | record `DocumentReview(changes_requested)` + comments; notify PM |
| 3 | `resume_editing` | needs_rework → draft | PM | — | edits open again |
| 4 | `approve` | in_review → agent_ready | Engineer | `all_comments_resolved` · `has_acceptance_criteria` · review = approved | **🔒 lock spec content** (`Document.is_locked=True`) · **snapshot** (`spec_transactions.snapshot`) · record named approver |
| 5 | `claim` | agent_ready → in_progress | Agent | **`spec_ready`** (readiness==agent_ready) · **`spec_locked`** | 🔒 issue **claim-lock** (`is_locked/locked_by_id`) · assign agent to sections |
| 6 | `report_blocker` | in_progress → needs_rework | Agent | — (spec inadequate) | 🔓 release claim-lock · 🔓 unlock spec for PM · record blocker reason |
| 7 | `complete` | in_progress → done | Agent | `pre_close_check`: all ACs `met`+evidence · spec not stale | close issue · release claim-lock |

---

## 4. The two locks

These are **distinct** primitives — different owners, lifetimes, and purposes.

| | **Spec content lock** | **Issue claim lock** |
|---|---|---|
| Purpose | Freeze the PRD so the agent works against an immutable version | One agent owns the work item while running |
| Field | `Document.is_locked` (+ `spec_transactions` snapshot) | `Issue.is_locked / locked_by_id / locked_at / lock_reason` (exists) |
| Set on | `approve` (#4) | `claim` (#5) |
| Released on | `report_blocker` (#6) / force-unlock (owner/admin) | `complete` (#7) / `report_blocker` (#6) / TTL |
| Owner | the approval | the agent |

The spec content lock is the accountability teeth: `claim` (#5) checks
`spec_ready ∧ spec_locked`, so an agent **cannot start** on an unapproved spec.

---

## 5. Accountability mapping

**Guiding principle:** agents and humans work hand in hand, but **accountability sits
with humans**. The test for any action: if it *executes* work, an agent may do it; if
it *assigns responsibility or releases work downstream*, a human must do it.

| Action | Allowed actor |
|---|---|
| Draft/edit spec, submit for review | agent **or** human (collaborative) |
| Claim, implement, mark AC `met` (with evidence), `report_blocker` | agent **or** human |
| **Approve → agent_ready**, **request changes**, **waive AC**, **verify**, **force-unlock** | **human only** |

Enforced with `user_type == "agent"` checks: `approve_spec` / `request_spec_changes`
call `_require_human`; `verify_document`, AC `waived`, and `force-unlock` were already
human-only.

- **PM** — accountable for clearing the bar at #1/#4. `has_acceptance_criteria` is a
  *hard gate*: a half-baked PRD cannot advance.
- **Engineer** — accountable at #4. Approval is a named, recorded `DocumentReview`.
- **Agent** — accountable at #7. Cannot close without AC evidence.
- **The `report_blocker` loop (#6)** records every spec bounce against the PRD,
  yielding a metric: *which PMs ship agent-unready specs, and how often.*

---

## 6. Build delta

### Reuse as-is
`TransitionGate` + `gate_checker` condition library · `DocumentReview` (approver of
record) · `AcceptanceCriterion` · `Document.is_locked` · `spec_transactions`
(`snapshot` / `check_stale` / `pre_close_check`) · issue claim-lock ·
`force-unlock` (owner/admin).

### New (small)
1. **`readiness` enum** on `Document` (or spec): `draft | in_review | needs_rework | agent_ready | in_progress | done`. (Default `draft`. `create_all` adds the column on a fresh DB; **existing dev DB needs a manual `ALTER TABLE`** — alembic is bypassed here.)
2. **Three gate condition types** in `gate_checker`:
   - `has_acceptance_criteria` — every section linked to the spec has ≥1 AC.
   - `spec_ready` — `readiness == agent_ready`.
   - `spec_locked` — spec `Document.is_locked` is true.
3. **Couple `claim_issue`** (`apps/api/app/api/agent.py:522`) to require
   `readiness == agent_ready ∧ is_locked` before allowing a claim.
4. **`report_blocker` transition** — release claim-lock, unlock spec, reroute to
   `needs_rework`, record reason (emit a beads event for the audit loop).
5. **Readiness transition endpoints** — `submit_for_review`, `request_changes`,
   `approve`, `resume_editing` with RBAC role checks (PM/member vs engineer/admin).

### Frontend
- Spec readiness badge + state on the doc/spec view.
- `Submit for review` (PM), `Approve` / `Request changes` (engineer) actions.
- "🔒 Locked — agent-ready" banner; PM edit disabled while locked.
- Agent `Report blocker` action + reason; surfaces the bounce in the activity feed.

---

## 7. Federation fit

`readiness`, the gates, and the locks are **native to this platform**. The work item
may still live in (and sync to) Jira/Linear. The agent's claim flow queries this
platform's readiness state, not the tracker — so gating works regardless of where the
issue of record lives.

---

## 8. Rollout / phasing

- **P1 — Enforcement core:** `readiness` field, the three gate conditions, the
  `claim` coupling. (Makes the hard stop real.)
- **P1 — Human loop:** readiness transition endpoints + RBAC, `approve` lock+snapshot.
- **P2 — Agent loop:** `report_blocker` transition + audit event.
- **P2 — UI:** readiness badge, approve/request-changes/report-blocker actions, locked banner.
- **P3 — Metrics:** spec-bounce analytics (ties into `nhi.8`).

---

## 9. Open questions

- Does `readiness` live on the **Document** (whole PRD) or per **SpecSection**?
  Plan assumes Document-level; per-section is possible but heavier.
- Are "PM" and "Engineer" new RBAC roles, or do we map them to existing
  `member` / `admin` + the assigned reviewer? (Plan assumes the latter.)
- Should `approve` require **all** sections to have ACs, or allow waivers (mirroring
  `AcceptanceCriterion.status = waived`, humans only)?
- Lock granularity: freeze the entire spec doc, or only approved sections (allowing
  parallel authoring of un-approved sections)?

---

## 10. Acceptance criteria (feature-level)

- A spec cannot reach `agent_ready` unless every section has ≥1 acceptance criterion
  and the engineer review is approved (gate enforced, not advisory).
- On `approve`, the spec content is locked and snapshotted; PM edits are blocked.
- An agent `claim` is **rejected** unless `readiness == agent_ready ∧ spec_locked`.
- `report_blocker` releases both locks, reroutes to `needs_rework`, and records the
  reason as an auditable event.
- `complete` is blocked until all ACs are `met` with evidence and the spec is not stale.
- The full chain (PM authored → engineer approved → agent claimed → evidence → done)
  is reconstructable from one system.
