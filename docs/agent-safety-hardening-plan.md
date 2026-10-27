# Agent-safety hardening (step 1 of the agent-readiness review)

**Status:** implemented on `feat/agent-safety` · **Date:** 2026-10-27 · **Scope:** API + MCP only (no new UI)

## Why

The agent-readiness review (2026-10-27) found that Atlas's agent loop (find → claim → evidence →
hand off → human closes) is strong, but four holes would hurt the first real agent team:

1. Agents can't open workspace documents.
2. A personal API key turns an agent into a "human" that can approve, waive and move protected labels.
3. Issue locks get orphaned, and agents compete for claimed work.
4. Agents read the live spec instead of the version their issue was linked to.

Plus a handful of small bugs that make agents fail. This spec fixes those. Data-integrity work
(edit conflicts, pagination, idempotency, durable notifications, untrusted-content isolation) is
step 2 and gets its own spec.

## Goals / non-goals

**Goals:** an agent using only MCP can:
- read and edit every document it is allowed to;
- never perform a human-only action;
- never hold a lock after it dies;
- work against the exact spec version its issue points at.

**Non-goals:**
- new web UI;
- conflict detection on doc edits (step 2);
- per-key scopes or expiry (step 2);
- changing *who* may act on workspace docs (only *how they are reached*).

---

## A. Agents can reach workspace documents

**Problem.** Every MCP document tool calls `/repos/{owner}/{repo}/documents/...`. The resolvers
(`_resolve_doc_for_read`, `_get_doc_in_repo_or_404` and ~60 inline filters in
`apps/api/app/api/documents.py`) require `Document.repository_id == repository.id`. Workspace
documents have `repository_id = NULL`, so agents get 404. Since migration 0162 that includes every
former product doc.

**Design.**
- One scope helper in `documents.py`, `_doc_scope(repository)`. It matches docs where
  `repository_id == repo.id` **or** (`repository_id IS NULL` **and** `workspace_id == repo.workspace_id`).
  So a repo's tools also see its workspace's docs. That is the same rule attachments already use
  (`services/attachments.attach_document`).
- `doc_access.effective_role` learns the workspace case. For a workspace doc, the role comes from
  the workspace document grants (`docs_viewer` / `docs_editor` via FGA when enabled; workspace
  membership otherwise), **not** from repo membership. This mirrors
  `workspace_scoped.list_workspace_documents`, so nobody gains access they don't already have in
  the web app.
- Bound agents: the existing tenant check already confines them to the key's workspace, so no new
  enforcement is needed.
- **Phase A1 (this spec):** switch the read/write resolvers the MCP tools use:
  - `get_document`, `update_document` (incl. draft), `publish`/`discard_document_draft`;
  - version labels, `set_document_stage`;
  - document references, `link_document_to_issue`;
  - `list_documents` (adds workspace docs, marked `"scope": "workspace"`).
- **Phase A2 (step 2):** the remaining repo-only routes (sign-off, legal hold, properties, export,
  sections/ACs on workspace docs).

**Acceptance criteria.**
- AC-A1: `get_document` and `update_document` over MCP succeed on a workspace doc in the repo's
  workspace, and 404 for a workspace doc in another workspace.
- AC-A2: A user with no workspace doc grant (FGA on) gets 403 on a workspace doc via the repo
  route, exactly as on the workspace route.
- AC-A3: `list_documents` returns repo docs + the workspace's docs, each with `scope`.
- AC-A4: Existing repo-doc behaviour and tests are unchanged.

---

## B. API-key requests can never act as a human

**Problem.**
- Human-only gates check `user.user_type == "agent"` (127 call sites in 33 files).
- `POST /api/v1/auth/api-key` lets any user mint a `gpc_` key on **their own human account**.
- An agent configured with that key passes every human-only gate (approve spec, waive AC,
  supersede, protected labels, ship release, decide proposal).
- Scoped-tool enforcement also skips it, because it isn't a bound agent key.

**Design — classify by credential, not only by account.**
- In `middleware/auth.get_current_user_or_api_key`, when the principal was authenticated with an
  API key, set a request-scoped flag on the user object: `user._via_api_key = True` (the
  instance is per-request in the session).
- Add `core/actors.py`:
  - `acts_as_agent(user) -> bool` = `user_type == "agent" or getattr(user, "_via_api_key", False)`;
  - `require_human(user, action: str)`, which raises 403 with
    `"<action> needs a person signed in to Atlas — API keys can't do it"`.
- Replace the human-only checks (`user_type == "agent"`, `_is_agent`, `_require_human`) with
  `acts_as_agent` / `require_human`. Mechanical change, guarded by a test that greps for stray
  `user_type == "agent"` comparisons outside `core/actors.py` and `agent_authz.py`, so new code
  can't reintroduce the hole.
- Leave capability checks that are *about the account* alone: for example "is this an agent user"
  for listing or display, and minting agent keys.
- Personal keys keep working for everything an agent may do (claim, comment, edit drafts, mark AC
  met with evidence). They just can't do human-only actions. Humans do those in the web app
  (JWT session).
- Settings page copy for the personal key: "For agents and scripts. Approvals, waivers and other
  sign-offs need you signed in to Atlas."

**Acceptance criteria.**
- AC-B1: With a personal `gpc_` key of a human owner, approve spec, waive AC, move a protected
  label, supersede, ship release and decide proposal all return 403 with the message above.
- AC-B2: The same human, signed in with a JWT, can still do all of them.
- AC-B3: The same key can still claim, comment, update a draft and mark an AC met with evidence.
- AC-B4: The guard test fails if a new `user_type == "agent"` comparison is added outside the
  allowed modules.

**Open question B-Q1:** do any CLI flows (`packages/cli`) legitimately approve or waive via a
key? If yes, they need a human device-login (JWT), not a key. *Proposed: no exceptions.*

---

## C. Lock lifecycle: no orphans, no contention

**Problem.**
- `tasks/run_reaper.reap_stale_runs` marks runs `stale` but never frees the run's issue lock.
- Agents can't release their own claim: `/issues/{n}/unlock` is JWT-only and has no MCP tool.
- `list_ready_work` deliberately includes issues claimed by someone else, so agents race and get 423.

**Design.**
- **Reaper releases locks.** When a run goes stale, free the lock on its bound issue(s)
  (`run.issue_id` + `RunBead` rows) **only if** `issue.locked_by_id == run.user_id`:
  - reuse `run_control._release_lock`;
  - put `in_progress` back to `open`;
  - record a `lock_released_stale` event in the issue's activity timeline: "Released: the agent
    stopped reporting (last seen …)." (An activity event rather than a comment, because comments
    need a human author and there is no system user.)
- Separate grace setting `LOCK_RELEASE_GRACE_SECS` (default = heartbeat timeout + 10 min), so a
  briefly disconnected agent isn't kicked off immediately.
- Locks with **no** live run older than `ORPHAN_LOCK_SECS` (default 24h) are also released, to
  cover agents that never opened a run.
- **Release my claim.**
  - New `POST /repos/{o}/{r}/agent/release/{number}` (API-key auth). The lock holder, or an owner
    or admin, may release.
  - Optional `reason` posted as a comment. Status goes back to `open` unless it is `blocked`.
  - MCP tool `release_claim(issue_number, reason?)`, mapped in `ros_tools`.
- **Ready queue without contention.**
  - `list_ready_work` excludes issues locked by **another** principal by default, and keeps the
    caller's own claimed issues, flagged `claimed_by_you: true`.
  - New param `include_claimed=true` restores the old behaviour for orchestrators.
  - Also exclude issues whose linked spec isn't `agent_ready` + locked, since `claim` would refuse
    them anyway. Expose that as `include_unready=true` for planners.
- **My work.** MCP `list_my_claims()` returns the caller's locked issues with lock age and run
  status.

**Acceptance criteria.**
- AC-C1: A run whose heartbeat stops past the grace period has its issue unlocked by the reaper.
  The issue gets an activity event, and the next agent can claim it.
- AC-C2: The reaper never frees a lock held by a different principal than the run's.
- AC-C3: `release_claim` by the holder frees the lock. By a non-holder, non-admin it returns 403.
- AC-C4: `list_ready_work` hides issues claimed by others, shows the caller's own with
  `claimed_by_you`, and `include_claimed=true` shows everything.
- AC-C5: `list_ready_work` hides issues whose spec isn't ready; `include_unready=true` shows them.

---

## D. Work against the pinned spec version

**Problem.**
- `issue_documents.linked_revision_id` records the spec version an issue was linked to, but
  `get_issue_context` / `assemble_context` read the **live** revision.
- No MCP tool reads a revision by number, lists revisions, or diffs two versions.

**Design.**
- `get_issue_context` adds `linked_specs`: each linked doc's text at the linked revision (live if none
  is pinned). (`specs` was avoided: it was an older, removed shape of this response.)
- When live has moved past the pin, the response adds `spec_drift`:
  `{document_id, pinned: N, live: M, summary_of_changes}`.
  - The summary is server-side: section-level added/removed/changed counts, reusing the
    section-merge diff (`services/section_merge`).
  - The agent is told: "The spec changed after this issue was linked; ask a human before building
    on v{M}."
- `get_document` gains `revision_number` (and keeps `label`).
- New MCP tools:
  - `list_document_revisions(document_id, limit=20)`: number, summary, author, created_at, labels,
    is_live.
  - `diff_document_revisions(document_id, from_revision, to_revision)`: unified diff of the
    markdown, truncated at a size budget with a "truncated" flag, plus the section counts.
- Both read endpoints get server routes (`GET .../revisions`, `GET .../revisions/diff`), so the
  web app's client-side diff can move onto them later.

**Acceptance criteria.**
- AC-D1: An issue linked at v2 of a spec now at v4 gets v2 content from `get_issue_context`, plus
  `spec_drift {pinned: 2, live: 4}`.
- AC-D2: An issue with no pin gets live content and no `spec_drift`.
- AC-D3: `get_document(revision_number=N)` returns that revision. An unknown N returns 404. A draft
  revision is never returned by number.
- AC-D4: `diff_document_revisions` returns a correct diff for two published revisions and respects
  the size budget.

---

## E. Small bugs that make agents fail

| # | Bug | Fix |
|---|---|---|
| E1 | `milestone_closed` automations run twice: handler registered in `api/issues.py:58` **and** `api/automations.py`; `EventBus.on` doesn't dedupe | Register once. Make `EventBus.on` ignore a duplicate (event, handler) pair. |
| E2 | MCP `update_issue` docs say priority `urgent`; the enum is `critical` → 422 | Fix the docstring, and accept `urgent` as an alias for `critical`. |
| E3 | MCP `report_blocker` → `/agent/report-blocker` returns 409 unless a linked spec is in flight, and never sets `status="blocked"` | Accept any claimed issue. Set `status="blocked"`, record the reason as a comment + audit event, emit `issue_blocked`, keep the lock (`release=true` frees it). |
| E4 | `claim` and `mark_dev_done` change status without emitting events, so automations and Linear sync miss `in_progress` / `dev_done` | Emit `issue_status_changed` from both (and from `report_blocker`). Offered as an automation trigger, which needs one new `triggerevent` enum value (migration 0163). |
| E5 | Issue list `group` filter claims to include descendants but doesn't. An unknown group or release name returns **all** issues. | Use an ltree descendant match. An unknown name returns an empty list (with `unknown_filter` in the response). |
| E6 | Stale agent docs: `apps/mcp/README.md` (removed tools, "~78 tools"); `.mcp.json.example` server name `gpm` vs `ros` read by the CLI and telemetry; the `ros-workflow` skill says `close_work` silently no-ops (fixed in code) | Regenerate the README tool list from `server.py`. Rename to `ros`. Update the skill: keep verify-after-close and drop the "silently no-ops" warning. |

**Acceptance criteria.** One regression test per row (E6: a test that the README tool list
matches the tools registered in `server.py`).

---

## Rollout

- **Order:** B (security) → C → A → D → E. B and E2/E3 are small and ship first.
- **Migrations:** one — 0163 adds the `ISSUE_STATUS_CHANGED` value to the automation trigger enum
  (E4). The lock release uses existing columns; the settings are env vars.
- **Flags:**
  - B ships unflagged (it closes a hole).
  - C's reaper release is behind `RUN_REAPER_RELEASES_LOCKS` (default **on**), so it can be switched
    off if it misbehaves.
  - A, D and E are unflagged.
- **Tests:**
  - Each AC above becomes a pytest.
  - MCP tool additions must pass `test_ros_tools_coverage.py`. New writes (`release_claim`) are
    mapped to the developer role.
  - Full API suite must stay at today's baseline (15 known pre-existing failures).
- **Deploy:** API + worker (reaper) + MCP images. No web change.

## Issues to file (production Atlas `marut/atlas`)

Epic **"Agent-safety hardening"**, with children:

1. API-key requests can't perform human-only actions (B)
2. Reaper releases orphaned locks + `release_claim` + `list_my_claims` (C)
3. Ready queue excludes others' claims and unready specs (C)
4. MCP document tools reach workspace docs, phase A1 (A)
5. Pinned spec version in `get_issue_context` + `spec_drift` (D)
6. Revision tools: get by number, list, diff (D)
7. Agent-facing bug fixes E1–E5
8. Agent docs refresh E6
