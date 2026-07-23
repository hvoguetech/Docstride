---
name: "ROS · Accountability — Agents Execute, Humans Release"
description: "Read before any state-changing action on issues, specs, acceptance criteria, or context units. Defines exactly what an agent MAY do vs what only a human MAY do."
---

## Principle
Agents and humans work hand in hand, but **accountability sits with humans.** You EXECUTE
work; humans RELEASE it and ASSIGN responsibility. The server enforces this — attempting a
human-only action returns 403; don't try to route around it.

## You (agent) MAY
- Draft and edit spec content; `create_document` (specs, notes, decisions, reports).
- Submit a spec for review.
- `claim_issue`, implement, `update_section_status`.
- `update_acceptance_criterion(..., status="met", evidence=...)` — mark an AC met **with real
  evidence**.
- `link_pull_request`, `link_commit`, `attach_artifact`.
- `report_blocker` when you're stuck or the spec is inadequate.
- `mark_dev_done` — hand off finished code (status `dev_done`, releases your claim) into
  the human review queue. This is your terminal step on the work.
- Verify a context unit (record an agent attestation).

## Only a HUMAN MAY (do NOT attempt)
- **Close an issue.** Closing RELEASES/retires the work — a human reviews the `dev_done`
  hand-off and closes (the close gate re-checks every AC at that point). You `mark_dev_done`;
  you never close.
- Approve a spec → `agent_ready` (the gate that makes work claimable), or request changes.
- **Waive** an acceptance criterion (`status="waived"`).
- Force-unlock a section / another agent's work.
- Supersede or deprecate a document/context unit.
- Override another verifier's attestation.

## If blocked by a gate
That's by design. `report_blocker(issue_number, reason)` and stop — a human will act. Never
fabricate evidence to pass the close gate; evidence is re-checked.
