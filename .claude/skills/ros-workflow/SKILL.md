---
name: ros-workflow
description: THIS repo's instance glue for issue tracking — use the production `ros` MCP against marut/atlas (not local bd), plus repo-specific close + git rules. Read alongside the ros-* skills for the general method.
metadata:
  tags: atlas, ros, mcp, issue-tracking
---

## When to use

Read before any issue tracking in **this** repo. This skill holds only what's specific to
this repo/instance — the **general method lives in the platform `ros-*` skills**, which are
the single source of truth for how to work. Read those for the actual loop:

- **`ros-agent-loop`** — the end-to-end loop: find → get context → claim → implement →
  meet ACs with evidence → link → **hand off (`mark_dev_done`)**. Agents hand off; humans close.
- **`ros-accountability`** — exactly what an agent MAY do vs what only a human MAY do.
- `ros-run-lifecycle`, `ros-specs-and-acceptance-criteria`, `ros-finding-code`,
  `ros-linking-prs-and-commits`, `ros-creating-and-managing-work`, `ros-releases`.

Don't duplicate that guidance here — if it's about the general method, it belongs in a
`ros-*` skill.

## Instance facts (this repo)

- **Tracker = production `marut/atlas` via the `ros` MCP** (`mcp__ros__*`, always
  `owner="marut", repo="atlas"`). This **OVERRIDES** the `bd`/beads guidance in the managed
  block of `CLAUDE.md` — do **not** use local beads for task tracking here.

## Handing off — `mark_dev_done` (agents), then a human closes

Your terminal step on the work is **`mark_dev_done(issue_number)`** — it sets status
`dev_done`, releases your claim, and moves the issue into the human review queue. **Agents do
not close here.**

**Fire it the moment PR linking is done — never leave the issue `in_progress`.** As soon as
you've `link_pull_request` (+ `link_commit`) for the claimed issue and its ACs are
met-with-evidence, call `mark_dev_done(issue_number)` in the same breath. Linking a PR is
*traceability*, **not** a hand-off: neither a `git push` nor opening/linking a PR transitions
the issue — only your explicit `mark_dev_done` does. So the tail of the loop is always
`link_pull_request` → `mark_dev_done`, back to back.

**Then VERIFY (never skip):** `get_issue(issue_number)` must show `status == "dev_done"` AND
`is_locked == false`. If not, the hand-off didn't land — say so and retry. (Same guardrail
shape as close-then-verify, below.)

When a **human** closes (after review), use **`update_issue(issue_number, state="closed")`**
or `close_work` — both run the AC-at-close gate (see `ros-specs-and-acceptance-criteria`) and
release the lock. Either way, **verify after closing**: `get_issue` must show
`state == "closed"` AND `is_locked == false`. (`close_work` once no-oped silently — atlas #145,
since fixed: it now 404s on an unknown issue — but verify-after-close stays the guardrail.)

## Claim before you push

Work + telemetry map to an issue only via a claim (`claim_issue` binds this session's run
to it — see `ros-run-lifecycle`). Before any `git push`/PR, confirm you've claimed the
issue this session; if not: **STOP**, highlight *"no Atlas issue is claimed for this
session,"* ask the user for the issue id (or `list_ready_work`), `claim_issue`, then push.
