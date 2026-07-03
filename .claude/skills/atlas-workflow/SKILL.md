---
name: atlas-workflow
description: How to track and drive work for THIS repo — use the production `ros` (GPM) MCP against marut/atlas, not local bd. Read when finding/claiming/closing issues, filing work, or ending a session here.
metadata:
  tags: atlas, gpm, ros, mcp, issue-tracking, close, verify
---

## When to use

Read this before doing ANY issue tracking in this repo: finding work, claiming,
implementing, closing, filing follow-ups, or ending a session. It overrides the
`bd`/beads guidance in the managed block of `CLAUDE.md` — this project tracks work in
**production `marut/atlas` via the `ros` MCP**, not local beads.

## The tools

Everything goes through the **`ros` MCP** tools (`mcp__ros__*`), scoped to
`owner="marut", repo="atlas"`. Never hand-roll HTTP; the tools carry auth + gates.

- Discover: `list_ready_work`, `list_issues(state=, search=, release=)`, `get_issue`,
  `get_issue_context`.
- Plan: `create_task(title, description, priority, task_type, parent_task_id)`,
  `add_dependency(issue_number, depends_on)`, `create_release`,
  `attach_issue_to_release`.
- Work: `claim_issue(issue_number)` → implement → `link_commit` / `link_pull_request`.
- Close: see below.

## The loop

1. **Find** — `list_ready_work` (optionally `--release`). Pick a ready item.
2. **Claim** — `claim_issue(issue_number)`. Locks it to you.
3. **Implement** — do the work; validate (tests/build).
4. **Link** — `link_commit(issue_number, commit_sha, branch, message)` after committing.
5. **Close + VERIFY** — the important part, below.

## Closing work — close, then VERIFY (do not skip)

**Close with `update_issue(issue_number, state="closed")`.** It flips `state` to
`closed` AND releases the claim lock.

**Then verify it actually landed** — never trust a close's return value alone:

```
get_issue(issue_number)  →  assert state == "closed" AND is_locked == false
```

If it's still `open` or still `locked`, the work is **NOT done** — say so and retry;
do not report it complete.

> Why: `close_work` returned `{"status":"closed"}` while leaving issues open + locked
> (atlas #145 — it resolved only by `external_ref`, so Postgres-native issues referenced
> by number silently no-oped). The bug is fixed, but **verify-after-close is the durable
> guardrail** regardless of any single tool. Prefer `update_issue(state="closed")` as the
> close call here.

## Accountability (agents execute, humans release)

You MAY: create/claim/implement/close your own work, mark ACs met **with real evidence**,
link commits/PRs, create releases, attach issues, `report_blocker`. You MAY NOT (human-only):
approve/ready a spec, **waive** an AC, force-unlock others' work, or **ship** a release.

## Git policy (conservative default)

Do NOT commit or push unless explicitly asked. When asked to commit, stage **only** the
files for the current issue (this repo often has concurrent sessions dirtying the tree —
verify each file's diff is yours before staging). End commit messages with the
`Co-Authored-By: Claude ...` trailer. Reference the atlas issue in the message (e.g.
`(atlas #143)`).
