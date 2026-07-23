---
name: "ROS · Creating & Managing Work"
description: "Use to file new tasks/bugs found while working, wire up blockers, browse/dedup issues beyond the ready queue, edit issue fields, and leave progress comments."
---

## Discover, don't duplicate
Before filing anything, check whether it already exists:
- `list_issues(state=..., labels=..., release=..., search=..., limit=50)` — query issues for
  discovery, dedup, and cross-reference beyond the ready queue.
- `get_issue(issue_number)` — a lightweight single-issue read (title/state/priority/labels).
  For full working context (spec + ACs) use `get_issue_context` instead.

## File new work you uncover
- `create_task(title, description, priority=2, task_type="task", parent_task_id=...)` — create
  a task/bug/sub-task discovered mid-implementation. `priority`: 0=urgent,1=high,2=normal,
  3=low,4=backlog. `task_type`: task | bug | epic | message. It's recorded as agent-created.
  - Rich fields (`labels`, `milestone`, `release`, `groups`) route through the full create path
    and are resolved by name — but in that mode `task_type`/`parent_task_id`/`spec_id` are NOT
    applied. Use a plain create (no rich fields) when you need those.
- `add_dependency(issue_number, depends_on)` — record that this issue is **blocked by** another.
  The ready queue hides a blocked issue until its blocker closes, so wiring this keeps work
  ordered correctly.

## Update fields and record rationale
- `update_issue(issue_number, state=..., priority=..., title=..., body=...)` — edit mutable
  fields (reprioritize, retitle, edit the body). Note: **you do not finish work by editing
  `state`.** An agent's terminal step is `mark_dev_done(issue_number)` (hand off for human
  review); a human performs the close. `update_issue` is for field edits, not for closing —
  and any state→closed transition is gated (every AC must be met-with-evidence) regardless of
  who calls it.
- `add_comment(issue_number, body)` — leave a progress note / rationale / hand-off on the issue
  timeline where human overseers can see it. Prefer a short comment over silent work.
