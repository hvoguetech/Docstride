---
name: atlas-workflow
description: THIS repo's instance glue for issue tracking — use the production `ros` MCP against marut/atlas (not local bd), plus repo-specific close + git rules. Read alongside the ros-* skills for the general method.
metadata:
  tags: atlas, ros, mcp, issue-tracking
---

## When to use

Read before any issue tracking in **this** repo. This skill holds only what's specific to
this repo/instance — the **general method lives in the platform `ros-*` skills**, which are
the single source of truth for how to work. Read those for the actual loop:

- **`ros-agent-loop`** — the end-to-end loop: find → get context → claim → implement →
  meet ACs with evidence → link → close.
- **`ros-accountability`** — exactly what an agent MAY do vs what only a human MAY do.
- `ros-run-lifecycle`, `ros-specs-and-acceptance-criteria`, `ros-finding-code`,
  `ros-linking-prs-and-commits`, `ros-creating-and-managing-work`, `ros-releases`.

Don't duplicate that guidance here — if it's about the general method, it belongs in a
`ros-*` skill.

## Instance facts (this repo)

- **Tracker = production `marut/atlas` via the `ros` MCP** (`mcp__ros__*`, always
  `owner="marut", repo="atlas"`). This **OVERRIDES** the `bd`/beads guidance in the managed
  block of `CLAUDE.md` — do **not** use local beads for task tracking here.

## Closing — prefer `update_issue`, then verify (repo-specific)

Close with **`update_issue(issue_number, state="closed")`** (flips `state` + releases the
lock), **not** `close_work`: `close_work` silently no-oped on Postgres-native issues here
(atlas #145). Then **verify it landed** — `get_issue(issue_number)` → assert
`state == "closed"` AND `is_locked == false`; if not, it's NOT done, say so and retry.
(The general AC-at-close gate is covered by `ros-specs-and-acceptance-criteria`.)

## Claim before you push

Work + telemetry map to an issue only via a claim (`claim_issue` binds this session's run
to it — see `ros-run-lifecycle`). Before any `git push`/PR, confirm you've claimed the
issue this session; if not: **STOP**, highlight *"no Atlas issue is claimed for this
session,"* ask the user for the issue id (or `list_ready_work`), `claim_issue`, then push.
