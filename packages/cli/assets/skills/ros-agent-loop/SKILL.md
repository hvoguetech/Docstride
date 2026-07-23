---
name: "ROS · Agent Development Loop"
description: "Read FIRST on any task in a ROS project. The end-to-end loop for finding, claiming, implementing, and closing work through the ros MCP tools."
---

## The loop
Everything you do flows through the **ros MCP** tools. Never hand-roll HTTP; the tools carry
auth, gates, and enforcement server-side.

1. **Find work** — `list_ready_work` returns issues with no unmet blockers and a spec that a
   human has released (`agent_ready`). Pick one.
2. **Get context** — `get_issue_context(issue_number)` for the issue + its spec/ACs. Need more
   background? `assemble_context(query, budget_tokens)` and `get_document(doc_id)` (see the
   `ros-assembling-context` skill).
3. **Claim** — `claim_issue(issue_number, agent_name, session_id)`. This atomically locks the
   work to you. If the claim fails (already locked / no longer eligible), pick another item.
   Open a run for telemetry/liveness — `open_run(...)` (see `ros-run-lifecycle`).
4. **Implement** — do the work in the repo. Plan your own micro-steps; the platform enforces
   *outcomes*, not a fixed path. Start by locating the code with `search_code(...)` (see
   `ros-finding-code`). File any sub-work you uncover with `create_task(...)` and wire
   blockers with `add_dependency(...)` (see `ros-creating-and-managing-work`).
5. **Record progress** — `update_section_status(section_id, ...)` as you complete spec sections;
   `link_pull_request(...)` / `link_commit(...)` for traceability (see `ros-linking-prs-and-commits`);
   `add_comment(...)` for rationale/hand-off notes. Heartbeat your run during long work.
6. **Meet acceptance criteria** — `update_acceptance_criterion(bead_id, ac_id, status="met",
   evidence=...)` with real evidence (PR URL, test log, CI link). See
   `ros-specs-and-acceptance-criteria`.
7. **Hand off (Dev Done)** — when every AC is met-with-evidence and your PR/commit is
   linked, `mark_dev_done(issue_number)`. This sets status `dev_done`, releases your claim,
   and drops the issue into the **human review queue**. This is your terminal step on the
   work: **you hand off, you do not close.** Closing is a human RELEASE action (see
   `ros-accountability`) — a human reviews and closes, and the close gate re-checks every AC. If
   you can't finish, `report_blocker(issue_number, reason)` instead.
8. **Verify the hand-off landed** — never trust the return value alone. `get_issue(issue_number)`
   and confirm `status == "dev_done"` AND the claim lock is released (`is_locked == false`). If
   it didn't take, the hand-off is **NOT done** — say so and retry; don't report it complete.
   (The issue's `state` stays `"open"` — that's correct, a human closes it.)
9. **End the run** — `close_run(run_id, status, outcome)` to close the session cleanly.

## Rules of thumb
- If you're unsure how to do something in ROS, `list_skills` then `get_skill(slug)`.
- You EXECUTE work; you never RELEASE it. You cannot approve specs, waive ACs, unlock
  others' work, or **close an issue** — you `mark_dev_done` and a human closes. See
  `ros-accountability`.
- One claimed item at a time; hand off (`mark_dev_done`) or report a blocker before moving on.
