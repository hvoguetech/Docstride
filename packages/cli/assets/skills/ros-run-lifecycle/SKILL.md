---
name: "ROS · Run Lifecycle (Telemetry & Liveness)"
description: "Use at the start, during, and end of a work session — open a run, heartbeat it while working, and close it so the platform tracks activity and the reaper doesn't mark you stale."
---

## Bookend every session with a run
A **run** is the platform's record that an agent session happened — it powers activity
telemetry and the staleness reaper. Open one when you start, keep it alive, close it when done.

1. **Open** — at session start:
   `open_run(session_id, agent_name, model, issue_number=<the issue you're working>,
   git_branch=..., git_commit=...)`. Returns a `run_id` — keep it.
2. **Heartbeat** — during long work: `heartbeat_run(run_id)` on a short interval. It's cheap
   and idempotent; it bumps `last_seen` so the **reaper doesn't kill your run as stale**.
3. **Close** — when finished: `close_run(run_id, status, outcome)`.
   `status` is one of `completed | failed | aborted`. Put a one-line result in `outcome`.

## Rules of thumb
- Tie the run to the issue you claimed (`issue_number`) so activity is attributable.
- If your work spans a break or a long-running build, keep heartbeating — a reaped run looks
  like an abandoned session.
- Always close, even on failure (`status="failed"`), so the run isn't left dangling.
