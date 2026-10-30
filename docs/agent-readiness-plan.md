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

## Order and status

M1 → M2 → M3 → M4. Each milestone: tests per item, full API suite at baseline, deploy.

| Item | Status |
|---|---|
| 1.1 Agent file links via Atlas | done — agents get the Atlas download route; MCP makes it absolute |
| 1.2 Durable notifications | done — `notifications` table (migration 0167), mark-read by id, unread count, read-all |
| 1.3 Failing-test triage | done — 1 real bug (issue-view timestamps came back in two time zones); 11 stale or environment-dependent tests updated (see below) |
| 1.4 Deploy | done 2026-10-30 — AWS `ros-production` at c0318333 (api, worker, mcp, web); migrations 0162→0168 applied; RDS snapshot `atlas-production-pre-c0318333` taken first |
| 2.1 Agent changes feed | done — `/workspaces/{slug}/agent-changes` + nav page; issue changes by agents/API keys, agent document revisions, pending drafts |
| 2.2 Drafts policy | done — `workspaces.agent_edits_as_drafts`; agent revisions forced to drafts (agent + general revision routes); agents can't publish |
| 2.3 Undo | done — title, description, type, priority, board status, milestone, assignees, labels; 409 if the field moved on; `change_undone` event |
| 2.4 Agent badge | done — issue timeline shows agent / API key and undone changes; `issue_events.actor_type` + `run_id` (migration 0168) |
| 2.5 Daily digest | not started |

**1.3 triage detail.** Real fix: `POST /issues/{n}/view` now returns `previous_viewed_at` in UTC.
Tests updated for intended changes: first document revision is 0 (fd9d9067); fleet summary has
`waiting` (journal); chat-ask inbox link anchors to the message; runs are tenant-guarded (read as the
agent); the confined role is `customer` (`user` is a project-access role); Slack's app-level endpoint
needs a mapped channel; `/spec` prompt wording (c5219233); planner "not configured" reason wording.
Made environment-independent: the two "disabled without key" tests clear the key themselves; the
builder refine test stubs the Celery dispatcher (no Redis needed).
