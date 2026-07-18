---
name: "ROS · Specs & Acceptance Criteria"
description: "Use when a task has a linked spec/PRD. How to read spec sections and acceptance criteria and satisfy the close gate — every AC met with evidence."
---

## The contract
A spec is decomposed into **SpecSections** (`not_started → in_progress → implemented →
reviewed`) and **AcceptanceCriteria** (`not_met → met`). The ACs are the contract: **work
cannot close until every AC is `met` with evidence** (or a human `waived` it).

## Steps
1. Read the spec: `get_issue_context(issue_number)` and `get_document(doc_id)` for the full body.
2. For each spec section you work, move it along with `update_section_status(section_id,
   status=..., linked_pr_url=...)`.
3. For each acceptance criterion, when genuinely satisfied:
   `update_acceptance_criterion(bead_id, ac_id, status="met", evidence="<PR url / test log / CI link>")`.
   - Evidence is **required** for `met` and is re-verified — a bare assertion is rejected.
   - Match the AC's `verification_method`: `manual` (human-checkable evidence) or
     `automated:<test_ref>` (cite the passing test/CI run).
4. When all ACs are met-with-evidence and your PR/commit is linked, hand off with
   `mark_dev_done(issue_number)` — the issue moves to `dev_done` for human review + close.
   You don't close; a human does, and the close gate re-checks every AC then. (If you find an
   AC you can't satisfy, don't force it — `report_blocker`.)

## If the spec is wrong or incomplete
Do NOT invent requirements or waive ACs (human-only). `report_blocker(issue_number, reason)`
describing the gap so a human can revise the spec and re-release it.
