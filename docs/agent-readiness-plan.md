# Agent readiness — execution plan

**Goal:** take the agent loop that's built (claim → context → plan → progress → questions → files →
PR / commit → dev done → human close) from "works" to "teams can rely on it". Builds on
`docs/agent-work-journal-plan.md` and `docs/agent-first-plan.md` (phases 1–3 there are the source for
M2–M4 here).

Branch: `feat/agent-readiness` (off `master` @ 5724c6db). One migration per milestone, numbered after
the current head (0166).

---

## M1 — make the current loop trustworthy

| # | Work | Why |
|---|---|---|
| 1.1 | **Agent file links go through Atlas.** For agent callers, file URLs in `list_issue_files`, `get_issue_context` and `read_issue_file` point at the Atlas download route (which logs the read, then redirects to storage), never a presigned S3 link. | In production files are on S3: an agent downloading a presigned link directly isn't logged, so the "built from" snapshot wrongly says *not read*. |
| 1.2 | **Durable notifications.** Replace the in-memory store behind the notification bell with a `notifications` table (recipient, type, message, data, read_at). Mark-read by id; unread count. | Today they're lost on restart and not shared across API instances. (Agent questions are already durable — they're `Mention` rows in the inbox.) |
| 1.3 | **Triage the 12 pre-existing failing API tests.** Fix the ones that are real regressions, update the ones that test removed behaviour. | A red baseline hides new breakage. |
| 1.4 | **Deploy** api + worker + MCP + web (qa first, then production). Migrations 0164–0167. | Nothing since the work journal is live. |

**Acceptance:** an agent that downloads a file it got from `list_issue_files` shows as *read* in the
next snapshot; notifications survive an API restart; the full API suite is green (or every remaining
failure is documented as environmental).

## M2 — trust: people can see, review and undo agent work (agent-first phase 1)

| # | Work |
|---|---|
| 2.1 | **Agent changes inbox** (per workspace, filterable by repo / agent / kind): agent-made issue events and document revisions / drafts, newest first, with the run they came from. |
| 2.2 | **Policy "agent edits land as drafts"** (workspace setting): agent document edits are staged as drafts; the inbox lists them with Publish / Discard (people only). |
| 2.3 | **Undo an agent's issue change** from its event (status, assignee, labels, priority, fields). People only; the undo is itself logged. |
| 2.4 | **Agent badge + "agent changes" filter** on the issue timeline and document history. |
| 2.5 | **Daily digest** of agent activity per workspace (Slack / email via the existing channels). |

## M3 — safety hardening (agent-first phase 3)

| # | Work |
|---|---|
| 3.1 | **Project-scoped, expiring agent keys** — port `origin/fix/hash-agent-api-keys` (renumber its 0099 migration onto the current chain; hashing is already on master). |
| 3.2 | **Enforce the delegation ceiling** — call `fga.check_as_agent` so an agent can never do more than the person it acts for. |
| 3.3 | **Per-key and per-tool rate limits**; enforcement fails closed for writes. |
| 3.4 | Retire unbound (full-workspace) agent keys behind a grace period. |

## M4 — orchestration: agents triggered by events (agent-first phase 2)

| # | Work |
|---|---|
| 4.1 | **Durable event log** (outbox table) behind `event_bus`, with retries, `actor.user_type` in payloads and a loop guard (an agent's own events don't re-trigger it). |
| 4.2 | **"Run agent" automation action** + cron schedules for agents. |
| 4.3 | **`Idempotency-Key`** on agent writes (create_task, add_comment, create_document, link PR / commit). |

---

## M5 — several agents on one piece of work

The pattern: a lead agent splits a parent issue into subtasks (routing each to a named agent), each
agent claims one subtask and reports there, and the parent shows the whole team.

| # | Work |
|---|---|
| 5.1 | **Team view** — `GET /issues/{n}/team` + MCP `get_issue_team` + a Team card on the parent: one lane per subtask (agent, plan step, latest progress, run state, questions both ways, PRs, built-from-older-input, stuck after 30 min without an update) and a rollup. Refreshes every 15 s. |
| 5.2 | **Routing** — `create_subtasks` items take `assignee`; an agent assignee reserves the subtask (other agents don't see it in their ready queue and get 409 on claim); routed work comes first in the assignee's queue (`assigned_to_you`). |
| 5.3 | **Progress gate** — agents may post progress only on issues they've claimed or are assigned to (same rule as the plan); the error names the holder. |
| 5.4 | **Lanes** — the issue returns `agent_lanes` (latest update per agent); the Work card shows a lane per agent when several reported. |

## M6 — UX pass for agent work

Reviewed on real screens (headless screenshots), then:

| # | Work |
|---|---|
| 6.1 | **Author bug** — issues and comments now carry `author` (name + person/agent); the page showed "unknown" for every issue before. |
| 6.2 | **Issue layout** — Assistant pane closed by default (persisted choice still wins) so the content column has room; on a parent the Team card comes first and an empty Work card shrinks to one line; Work card status line stays on one line; the "Latest changes" banner no longer repeats plan / question / run events. |
| 6.3 | **Agents live** (`/workspaces/{slug}/agents-live`, nav) — questions waiting on you with one-click answers, a card per active agent (state, issue, step, progress, latest update, PRs, key expiry), work handed off for review, what shipped in the last day; refreshes every 15 s. API: `GET /workspaces/{slug}/agent-changes/live`. |
| 6.4 | **Agent changes** — routine events (created, plan updates, runs…) hidden unless asked, filter by agent, grouped by issue / document, undoable changes highlighted. |
| 6.5 | **Team page** — agents listed in their own section under the people. |

## M7 — Issue Details, redesigned

See `docs/issue-details-redesign.md`: the page answers *who is on the hook, for what, and what unblocks
the next person* from a server-side derivation (`GET /issues/{n}/next`, MCP `get_issue_next`) — stage
rail with owner, the "you first" ledger with inline actions, the definition of done, people and agents
kept apart. Built as `/issues/{n}/v2` beside the classic page.

## M8 — the agent loop on an issue (planned)

See `docs/agent-loop-plan.md`: rounds, hand-offs between roles, checks, artifacts with provenance,
feedback items, and tracks with per-track phases (per-issue override by developers; one-level
hierarchy in phase 2). Not started.

## Order and status

M1 → M2 → M3 → M4. Each milestone: tests per item, full API suite at baseline, deploy.

| Item | Status |
|---|---|
| 1.1 Agent file links via Atlas | done — agents get the Atlas download route; MCP makes it absolute |
| 1.2 Durable notifications | done — `notifications` table (migration 0167), mark-read by id, unread count, read-all |
| 1.3 Failing-test triage | done — 1 real bug (issue-view timestamps came back in two time zones); 11 stale or environment-dependent tests updated (see below) |
| 1.4 Deploy | done 2026-10-30 — AWS `ros-production` at c0318333 (api, worker, mcp, web); migrations 0162→0168 applied; RDS snapshot `atlas-production-pre-c0318333` taken first |
| Deploy M2.5–M4 | done 2026-10-30 — AWS `ros-production` at cacf0b62; migrations 0169→0170; RDS snapshot `atlas-production-pre-cacf0b62`; worker running the retry / schedule / digest jobs |
| 2.1 Agent changes feed | done — `/workspaces/{slug}/agent-changes` + nav page; issue changes by agents/API keys, agent document revisions, pending drafts |
| 2.2 Drafts policy | done — `workspaces.agent_edits_as_drafts`; agent revisions forced to drafts (agent + general revision routes); agents can't publish |
| 2.3 Undo | done — title, description, type, priority, board status, milestone, assignees, labels; 409 if the field moved on; `change_undone` event |
| 2.4 Agent badge | done — issue timeline shows agent / API key and undone changes; `issue_events.actor_type` + `run_id` (migration 0168) |
| 2.5 Daily digest | done — daily per workspace (beat `agents.daily_digest`): agent issue changes, undone changes, outputs (flagging ones built from an older input), drafts waiting, questions waiting; to Slack (if configured) + the owner's notifications; quiet workspaces get nothing |
| 3.1 Key expiry | done — `users.api_key_expires_at` / `api_key_last_used_at` (migration 0169); mint + rotate take `expires_in_days`; expired keys get 401; Team list shows expiry / last use. (master already had hashed keys + optional repo scope, so the old `fix/hash-agent-api-keys` branch isn't needed) |
| 3.2 Delegation ceiling | done — an agent account reaches a project only if its creator can (`ensure_repo_access` + the three listing helpers); legacy agents with no recorded creator unchanged |
| 3.3 Rate limits + fail closed | done — per key (`AGENT_KEY_RATE_LIMIT_RPM`, 600) and per key + write tool (`AGENT_TOOL_WRITE_RPM`, 120), Redis-shared with in-process fallback, 429 + Retry-After; telemetry / run heartbeats exempt; enforcement errors refuse writes (503) but let reads through |
| 3.4 Retire unscoped keys | done — unscoped agent keys get `Deprecation` + `Warning` headers; refused after `UNBOUND_AGENT_KEYS_CUTOFF` (unset = warn only); Team list flags them |
| 4.1 Durable event log + loop guard | done — `event_outbox` (migration 0170) records every event_bus event with each handler's result; the worker retries only failed handlers with backoff (1, 2, 4, 8 min; failed after 5); payloads gain `actor.user_type`; a command's agent is never re-triggered by its own events; `issue_status_changed` can now trigger commands |
| 4.2 Run agent + schedules | done — automation action **Run Agent** (command slug + optional instructions); cron schedules per command (`/commands/{slug}/schedules`, five-field UTC, one catch-up tick, no backlog); rules can condition on `actor.user_type` |
| 4.3 Idempotency-Key | done — any POST/PUT/PATCH/DELETE with `Idempotency-Key` is applied once per credential for 24 h; retries replay the stored response (`Idempotent-Replayed: true`); same key on another route → 422; in-flight duplicate → 409; 5xx responses aren't stored |

**1.3 triage detail.** Real fix: `POST /issues/{n}/view` now returns `previous_viewed_at` in UTC.
Tests updated for intended changes: first document revision is 0 (fd9d9067); fleet summary has
`waiting` (journal); chat-ask inbox link anchors to the message; runs are tenant-guarded (read as the
agent); the confined role is `customer` (`user` is a project-access role); Slack's app-level endpoint
needs a mapped channel; `/spec` prompt wording (c5219233); planner "not configured" reason wording.
Made environment-independent: the two "disabled without key" tests clear the key themselves; the
builder refine test stubs the Celery dispatcher (no Redis needed).
| 5.1–5.4 Several agents | done — team view + Team card, routed/reserved subtasks, progress gate, per-agent lanes (no migration) |
| 6.1–6.5 UX pass | done — author fix, issue layout, Agents live, Agent changes cleanup, agents section on Team |
| 7 Issue Details v2 | done 2026-11-01 — derived stage / ledger / done gate / people + route, nudge, send-back, unblock actions; 2026-11-02 Hand to… + Split into subtasks; now THE issue page (classic + gstack rail removed, `/v2` redirects) |
| 8 Agent loop | planned 2026-11-04 — `docs/agent-loop-plan.md` (tracks → rounds + hand-offs → checks → artifacts → feedback → hierarchy) |
