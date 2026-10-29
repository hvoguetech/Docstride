# Agent work journal: plan, progress, feedback and subtasks on every issue

**Status:** implemented on `feat/agent-work-journal` · **Date:** 2026-10-27 · **Scope:** API + MCP + issue page

## Why

Agents should be able to work in the open on an issue, frequently:
- lay out a plan;
- push progress as they go;
- pick up feedback from people;
- split work into subtasks.

Today the pieces exist, but they're built for occasional use (review of 2026-10-27):

| Need | Today | Gap |
|---|---|---|
| Plan | none at issue level (planner is spec-only) | an agent's plan is a comment nobody can track |
| Progress | `add_comment`; `save_carryover` (not shown on the issue page); run heartbeats (Runs UI removed) | people can't see live progress; 50 updates = 50 equal-weight comments |
| Feedback | humans comment; agent re-reads everything via `list_issue_comments` | no "what's new since I looked", no way to ask a question and wait for the answer |
| Subtasks | `create_task(parent)`, `set_parent`, work-tree panel | one-by-one; retries and repeats create duplicates; no parent rollup; each create fires a Slack message |

At high frequency there are two more problems:
- **Noise:** every agent event gets a timeline entry and a notification.
- **Limits:** each credential is capped at 120 MCP requests per minute.

## Goals / non-goals

**Goals:** an agent can keep a live plan on an issue, post frequent progress, see only new feedback,
ask people a question and get the answer, and create many subtasks at once. Retries must be safe.
People see one readable picture on the issue page instead of a flood.

**Non-goals:**
- autonomous agent scheduling;
- multi-agent negotiation;
- editing/deleting ordinary human comments (separate issue);
- a general durable notification centre. Questions use the existing durable mention inbox; the
  in-memory notifications store is replaced in a later step.

## Principles

- **Agents execute, people decide** (unchanged). Agents plan, report, ask and split work. Only
  people answer an agent's question. The existing gates on claim and close stay as they are.
- **One record, several views.** Progress, questions and answers are comments with a `kind`, so
  everything an agent says lives in the issue's thread, the activity log and search. The issue page
  groups them.
- **Safe to repeat.** Every write an agent makes frequently is idempotent: the same call twice
  gives one result.

---

## A. A plan on every issue

**Data (migration).**
- New table `issue_plan_steps`:
  - `id`, `issue_id` (FK, cascade), `position`, `title` (≤300), `detail` (text);
  - `status`: `pending | doing | done | skipped`;
  - `updated_by_id`, `created_at`, `updated_at`.
- `issues` gains `plan_version` (int, default 0), `plan_updated_at` and `plan_updated_by_id`.

**API (repo-scoped, API-key auth).**
- `PUT /issues/{n}/plan {steps: [{title, detail?, status?}], expected_version?}`
  - replaces the plan, bumps `plan_version` and records a `plan_updated` activity event (old vs
    new step count).
  - Steps whose title is unchanged keep their id and status, so re-planning doesn't lose progress.
  - `expected_version` gives optimistic concurrency: a stale write returns 409.
- `PATCH /issues/{n}/plan/steps/{step_id} {status?, title?, detail?}`
  - updates one step and records a `plan_step_updated` event.
- `GET /issues/{n}/plan` returns the steps plus a rollup: `{done, total, doing}`.
- Who may write: the issue's lock holder, an assignee, or a human with repo write access. A plan
  isn't a gate, so agents may write it, but only on work they hold or are assigned to.

**Supersedes the atlas #259 working-memory plan** (`run_plans`, same `/issues/{n}/plan` route,
no UI or MCP tool). The route keeps accepting its `{text, status: todo|doing|done}` steps, with
`todo` stored as `pending`, and GET also returns `text`. Migration 0164 copies existing
`run_plans` into the journal plan. `get_issue_context.plan` now reads the journal plan.

**MCP:** `set_plan(issue_number, steps)`, `update_plan_step(issue_number, step, status)` (step by
id or position), `get_plan(issue_number)`. `get_issue_context` includes the plan.

**UI.**
- A **Plan** card at the top of the issue page:
  - a progress bar (done/total);
  - the steps with status icons and the current `doing` step highlighted;
  - "updated 3m ago by agent-x".
- People can comment on a step. That creates a comment with `meta.step_id`, which shows under the
  step and reaches the agent through `get_feedback` (C).

**Acceptance criteria.**
- AC-A1: `set_plan` with 5 steps returns `plan_version` 1, and `get_plan` shows 0/5 done.
- AC-A2: Re-planning with 3 of the same titles keeps those 3 steps' ids and statuses.
- AC-A3: `update_plan_step(..., done)` moves the rollup and records an activity event.
- AC-A4: An agent that neither holds the lock nor is assigned gets 403. A stale `expected_version`
  gets 409.

---

## B. Structured progress

**Data (migration).**
- `comments` gains:
  - `kind` (String(16), default `comment`): `comment | progress | question | answer`;
  - `meta` (JSONB): for progress `{step_id?, run_id?, percent?}`, for questions
    `{options, answered_by_comment_id?}`, for answers `{question_id, choice}`;
  - `addressed_at` / `addressed_by_id` (C).
- Existing rows stay `kind = comment`.

**API.**
- `POST /issues/{n}/progress {summary, step?, percent?, run_id?, client_key?}`
  - creates a `kind=progress` comment;
  - if `step` is given and the step is `pending`, marks it `doing`;
  - touches the run's heartbeat when `run_id` is given;
  - `client_key` makes it idempotent: the same key returns the existing comment.
- Progress comments **don't** fire `comment_added` automations or notifications. They are
  journal entries, not conversation.

**MCP:** `post_progress(issue_number, summary, step="", percent=None, client_key="")`.

**UI.**
- An **Agent activity** strip under the issue title: "agent-x · working on *Write migration* (step
  3/7) · updated 2m ago". The run state comes from the agent's run (`running` / `stale` /
  `paused`). This replaces the visibility the Runs screen used to give.
- Timeline: consecutive progress updates from the same author collapse to the newest one plus
  "N earlier updates", which expands on click. Session carryover notes (`save_carryover`) show in
  the timeline as a "Hand-off" entry.

**Acceptance criteria.**
- AC-B1: `post_progress` creates a progress comment and moves the named step from pending to doing.
- AC-B2: The same `client_key` twice creates one comment.
- AC-B3: A progress comment does not trigger `comment_added` automations.
- AC-B4: `GET /issues/{n}` returns `agent_activity {actor, step, updated_at, run_status}` from the
  latest progress comment.

---

## C. Feedback loop

**Unread feedback.**
- `GET /issues/{n}/feedback` (API-key auth) returns what the **caller** hasn't seen yet:
  - comments by anyone else of kind `comment` or `answer` (including step comments), newer than
    the caller's last check;
  - review decisions on the issue's linked specs since then.
- It returns them oldest first, then moves the caller's cursor.
- The cursor reuses the existing per-user `issue_views` row (server-side "last visited"), so no new
  table is needed.
- `?peek=true` reads without moving the cursor.
- **Addressed:** `POST /issues/{n}/feedback/{comment_id}/addressed {note?}` sets `addressed_at` /
  `addressed_by_id`, and the comment shows "Addressed by agent-x" on the issue page. An optional
  note becomes a reply.

**Questions for people.**
- `POST /issues/{n}/questions {question, options: [..], allow_other: true, notify?: username}`:
  - creates a `kind=question` comment;
  - sets the issue status to **`waiting`** (a new board status: the agent is waiting on a person,
    which is not the same as blocked);
  - pauses the agent's run so the reaper doesn't free the lock while it waits;
  - creates a **mention** for the person to notify, so it lands in their durable inbox. That person
    is `notify` if given, else the issue's human assignee, else the issue author, else the repo
    owner.
- Answering: on the issue page the question renders as option buttons plus "Other…". Answering
  posts a `kind=answer` comment linked to the question, puts the issue status back to
  `in_progress`, and the answer shows up in the agent's next `get_feedback`.
- **Only people answer** (`require_human`). An agent can't answer its own or another agent's
  question.

**MCP:** `get_feedback(issue_number, peek=False)`, `mark_feedback_addressed(issue_number,
comment_id, note="")`, `ask_question(issue_number, question, options, notify="")`.

**Acceptance criteria.**
- AC-C1: After a person comments, the agent's `get_feedback` returns that comment once. A second
  call returns nothing new. `peek` doesn't move the cursor.
- AC-C2: The agent's own comments and progress updates never appear in its feedback.
- AC-C3: `ask_question` sets status `waiting`, creates an inbox mention for the chosen person and
  pauses the run.
- AC-C4: A person answering returns status to `in_progress`, and the agent's next `get_feedback`
  includes the answer with the chosen option.
- AC-C5: An agent or API key answering gets 403.
- AC-C6: `mark_feedback_addressed` sets `addressed_*`, and the issue page shows it.

---

## D. Subtasks in bulk

**Data (migration).** `issues` gains `creation_key` (String(80), nullable), with a unique index on
(`repository_id`, `creation_key`) where it isn't null.

**API.**
- `POST /issues/{n}/subtasks {items: [{title, body?, type?, priority?, key?}], inherit: true}`:
  - creates up to 50 children of issue n in one transaction;
  - `key` (or, if missing, a normalized title) gives idempotency: an item whose key already exists
    in the repo, or whose title matches an existing **open** child of n, is returned as `existing`
    instead of created;
  - with `inherit`, children get the parent's primary spec link, release, milestone and labels;
  - the response is `{created: [...], existing: [...]}`.
- Rollup: `GET /issues/{n}` gains `subtasks {total, done, open}` (direct children; `done` =
  closed or dev_done).

**MCP:** `create_subtasks(issue_number, items)`. `create_task` gains an optional `key` with the
same idempotency.

**UI:** the linked-issues section header shows "Subtasks 7/12" with a bar. The issue list shows
the rollup on parents.

**Acceptance criteria.**
- AC-D1: `create_subtasks` with 5 items creates 5 children that inherit spec, release and labels.
- AC-D2: Calling it again with the same items returns them all as `existing` and creates nothing.
- AC-D3: An item duplicating an open child's title (case and whitespace ignored) is `existing`.
- AC-D4: The parent's `subtasks` rollup counts closed and dev_done children as done.
- AC-D5: More than 50 items returns 422.

---

## E. Noise control and limits

- **One message per batch:**
  - `create_subtasks` emits a single `subtasks_created` event, which sends one Slack message:
    "agent-x split #12 into 8 subtasks";
  - it does not fire per-child `issue_created` notifications;
  - automations still see each child's `issue_created` (rules may rely on it).
- **Agent journal entries are quiet:** progress comments, plan updates and feedback-addressed
  marks never notify. Questions notify exactly one person (C).
- **Rate limit:**
  - the MCP per-credential default goes from 120 to **300 requests/min**
    (`MCP_RATE_LIMIT_RPM`);
  - `MCP_RATE_LIMIT_BURST` (default 60) adds headroom on top in each one-minute window;
  - a 429 tells the agent how long to wait (`Retry-After`, seconds until the window resets).
- **Timeline weight:** agent-authored entries render compact (one line, muted). Human comments keep
  full weight.

**Acceptance criteria.**
- AC-E1: `create_subtasks` with 8 items sends one Slack notification, not eight.
- AC-E2: `post_progress` and `set_plan` send no notifications.
- AC-E3: Past `rpm + burst` requests in a minute, a request returns 429 with `Retry-After`.

---

## F. Progress sinks: send the journal to another system (configurable)

Progress belongs in a dedicated **Progress Tracking** product that's being built separately and
exposes an MCP server. So instead of hard-wiring a destination, each workspace chooses where its
journal events go. Atlas stays the system of record and forwards a copy.

**Data (migration).** New table `progress_sinks`:
- `id`, `workspace_id`, `name`, `kind`, `enabled`;
- `kind` is `mcp | webhook`. MCP is the main case; a webhook is the simple fallback;
- `endpoint_url`;
- `auth` (encrypted with the existing secrets helper, `core/crypto`): a bearer token or header
  name + value;
- `events`: the subset of `progress | plan_updated | plan_step_updated | status_changed |
  question | answer | subtasks_created`;
- `tool_name` (MCP), default `record_progress`, and an optional `arg_map` (JSONB) renaming fields
  to the target tool's parameters;
- `last_delivery_at`, `last_error`, created/updated stamps.

A workspace can have several sinks. With none configured nothing is sent: Atlas-only, which is the
default. Linear/Jira tracker sync is **not** used for progress (decision 3).

**Delivery.**
- Each journal event becomes one payload:
  ```json
  {"event": "progress", "workspace": "<slug>", "repo": "owner/name",
   "issue": {"number": 12, "title": "...", "url": "..."},
   "actor": {"username": "agent-x", "type": "agent"},
   "summary": "...", "step": {"position": 3, "title": "...", "status": "doing"},
   "plan": {"done": 2, "total": 7}, "at": "<ISO time>", "id": "<event id>"}
  ```
- Delivery is a Celery task after commit, so it never slows the agent's call. It retries with
  backoff (5 attempts) and then records `last_error`.
- For `kind=mcp`, Atlas acts as an **MCP client**: it opens a Streamable-HTTP session to
  `endpoint_url` and calls `tool_name` with the payload, remapped through `arg_map`. For
  `kind=webhook`, it sends a signed POST of the same JSON (HMAC header, as in the existing
  external-command webhooks).
- The event `id` is stable, so the receiver can de-duplicate retries.
- Order per issue is best-effort, and each payload carries `at`.

**Settings.**
- `GET/POST/PATCH/DELETE /workspaces/{slug}/progress-sinks` for the workspace owner/admin only.
  Secrets are write-only and never returned.
- `POST …/progress-sinks/{id}/test` sends a sample event and reports success or the error.
- UI: **Settings → Progress tracking**: add a sink (MCP URL + token, tool name, events to send),
  test it, and see its last delivery or error.

**Acceptance criteria.**
- AC-F1: With no sink, journal events are stored in Atlas and nothing is sent.
- AC-F2: An enabled MCP sink subscribed to `progress` gets one `tool_name` call per
  `post_progress`, with the payload remapped by `arg_map`. Unsubscribed events aren't sent.
- AC-F3: A failing sink retries, then records `last_error`, and the agent's call still succeeds.
- AC-F4: The sink's token is never returned by the API. Only owners/admins can manage sinks.
- AC-F5: The test endpoint reports the remote error message when the call fails.

## G. Questions in both directions, answered and resolved one by one

People also ask the **agent** questions, often several at once. Each answer must land against its
question, and a person decides when a question is settled.

**Model.** One question object for both directions: a `kind=question` comment whose `meta` holds:
- `direction`: `to_person` (an agent asks a person — part C) or `to_agent` (a person asks the agent);
- `status`: `open → answered → resolved`, or `needs_more` after a follow-up;
- `accepted_answer_id`, `resolved_by`, `resolved_at`.

Answers are `kind=answer` comments with `meta.question_id`; follow-ups are `kind=followup` comments
with `meta.question_id`. A question can have several answers and follow-ups, threaded in order. No
migration is needed: these are JSONB and VARCHAR values.

**Rules.**

| Step | `to_agent` (person asks) | `to_person` (agent asks) |
|---|---|---|
| Ask | a person; one question or many (one per line) | an agent (`ask_question`); the issue goes to `waiting` |
| Answer | the agent working the issue (or anyone with access) → `answered` | **people only** → `resolved` |
| Accept | **a person**: the asker, or a workspace owner/admin → `resolved` | — (answering resolves it) |
| Follow up | a person → `needs_more`; it goes back to the agent | — |

**Hand-off gate.** `mark_dev_done` is refused (409) while any `to_agent` question is `open` or
`needs_more`. Questions that are `answered` but not yet accepted don't block; the response lists
them under `warnings`.

**API.**
- `POST /issues/{n}/questions`: `{question}` or `{questions: [...]}`, optional `to: person|agent`.
  The direction defaults to `to_person` for an agent caller and `to_agent` for a person.
- `GET /issues/{n}/questions?status=&direction=` returns questions with threaded answers and
  follow-ups, plus counts (`open`, `answered`, `needs_more`, `resolved`, `total`).
- `POST …/questions/{id}/answer` (existing; rules above).
- `POST …/questions/{id}/resolve {answer_id?}` and `POST …/questions/{id}/follow-up {text}`, both
  for people.

**Agents.**
- `get_feedback` includes new questions and follow-ups addressed to agents, and always returns
  `questions_for_you`: the `to_agent` questions that are `open` or `needs_more`.
- `get_issue_context` carries the same list.
- MCP: `list_questions(issue_number, status="", direction="")` and
  `answer_question(issue_number, question_id, answer)`.

**UI.** A **Questions** panel on the issue page:
- "7 of 10 resolved", with Open / Answered / Resolved tabs;
- an "Ask the agent" box (one question per line);
- each card shows the question, then its answers and follow-ups in order, with **Accept** and
  **Ask follow-up** on answers;
- agent questions to people keep their one-click option buttons.

Questions move out of the main timeline into this panel.

**Progress sinks:** a `question_resolved` event is added. `question` and `answer` now cover both
directions.

**Acceptance criteria.**
- AC-G1: A person posts 3 questions in one call → 3 `to_agent` questions, each `open`.
- AC-G2: The agent answers question 2 → only question 2 is `answered`, and the answer is threaded
  under it.
- AC-G3: The asker accepts → `resolved` with `accepted_answer_id`. An agent or API key trying to
  accept gets 403, and so does a person who is neither the asker nor an owner/admin.
- AC-G4: A follow-up sets `needs_more`, and it shows up in the agent's `get_feedback` and
  `questions_for_you`.
- AC-G5: `mark_dev_done` returns 409 while a question is `open` or `needs_more`. With only
  `answered` ones it succeeds and returns `warnings`.
- AC-G6: An agent's question to a person still works as in C: only people answer it, and answering
  resolves it.

## H. One Work card on the issue page (UX revision, 2026-10-28)

The first UI added three separate blocks (activity strip, Plan card, Questions panel) and put
progress in the conversation timeline. That was hard to read and didn't say who wrote the plan. It
is replaced by a single **Work** card at the top of the issue:

- **"Waiting on you" banner** at the very top when an agent asked a person a question that's still
  open. Clicking it opens Questions.
- **Status line:** who is working, the current step ("step 2 of 4"), last update and run state,
  plus a progress bar. When no agent has reported, the card says so.
- **Tabs:**
  - **Plan:** done steps fold up, and the current step shows its latest progress underneath. People
    can comment on any step.
  - **Questions:** both directions, answers threaded, Accept / Ask follow-up.
  - **Activity:** the full progress log, newest first.

  The card opens on Questions when something needs a person, otherwise on Plan.
- **Who wrote the plan:** both people and agents can write and revise the plan. A person uses
  **Write a plan / Edit plan** (add, reorder, remove steps). A coding agent publishes its plan with
  `set_plan`. `issues.plan_written_by_id` (migration 0165) records the author of the current
  version; step status updates don't change it. The footer reads "Plan by alice", or "Plan by
  agent-x (agent) · last updated by bob". A revision by someone other than the previous author is
  noted in the activity log ("revised alice's plan").
- The conversation timeline keeps comments and audit events only. Progress, step comments and
  questions live in the Work card.

## I. Versioned issue files and "built from" provenance

People keep uploading new versions of the same file (mock data, a design export, a requirements
sheet). The agent should use the latest version, other files that are still valid must keep
working, and **nothing is lost**: months later you must be able to see which version a PR was built
from.

**Model (migration 0166).** The cursor for "changed since last look" lives in its own
`issue_file_looks` table, not on `issue_views`, so listing files never moves the feedback cursor.
- An issue file is a logical file with versions. `attachments` gains:
  - `asset_id` (the logical file; v1's own id), `version`, `supersedes_id`;
  - `status`: `current | superseded | deprecated`;
  - `note` (what changed), `sha256` (checksum);
  - `deprecated_reason`, `status_changed_by_id`, `status_changed_at`.

  Existing files become v1, current.
- `issue_file_reads`: (issue, attachment version, reader, run, time). It logs every time an agent
  reads a file through the API or MCP.
- `work_inputs`: one row per output, a **"built from" snapshot**:
  - the output: a pull request, a commit or a dev-done hand-off;
  - its run;
  - `files`: `[{asset_id, attachment_id, name, version, read: true|false}]`;
  - `specs`: `[{document_id, title, revision_number}]`.

**Rules.**
- **New version:** "Upload new version" of a file creates vN+1 (with a note). The previous current
  version becomes `superseded`. It is kept forever and stays downloadable.
- **Same-name upload:** the issue page asks "New version of X" (the default) or "Keep both as
  separate files".
- **Other files are untouched.** A new version of one file never changes another. Still-valid files
  stay `current`.
- **Deprecate / Restore:** a person retires a file with a reason, or brings it back. Retiring an
  input is a person's call (accountability rule).
- **History is permanent:** every upload, supersede, deprecate and restore is in the issue's activity
  log, and every version is downloadable.

**Agents.**
- `list_issue_files(issue_number, include_history=False)` returns current files only by default:
  name, version, note, uploader, date, size, `sha256` and an id.
  - `include_history` adds superseded and deprecated versions with their status.
  - `changed_since_last_look` lists versions uploaded, or files deprecated, since the agent last
    looked, so it downloads only what changed.
- `read_issue_file(issue_number, file_id)` returns a text file's content inline (up to 200 KB),
  otherwise a download link, and **logs the read**. Reads through the download route are logged
  too.
- `get_issue_context` includes `files` (current) and `files_changed`. `get_feedback` reports new
  versions and deprecations.

**"Built from" snapshots.**
- When an agent links a commit or PR, or marks dev done, Atlas saves a `work_inputs` row:
  - every file version the agent read on this issue since it claimed it, marked read;
  - every current file it didn't read, marked not read;
  - the spec revisions it worked against (the pinned revision, else live).
- The issue page shows each snapshot ("PR #42 · built from mock-data.json v1, spec v3"). When a
  newer version of an input exists, the snapshot is flagged **built from an older version** ("v1 →
  now v2"), and the agent's `get_feedback` says so.

**Acceptance criteria.**
- AC-I1: Uploading v2 of a file makes v1 `superseded` (still downloadable) and leaves other files
  `current`.
- AC-I2: `list_issue_files` returns only current versions; `include_history` returns all of them
  with status. An agent can't deprecate a file (403).
- AC-I3: `read_issue_file` returns text inline and logs the read with the agent's run.
- AC-I4: Linking a PR saves a snapshot with the versions the agent read (v1). After v2 is uploaded,
  the snapshot shows `stale: true` (v1 → now v2), and the agent's feedback reports it.
- AC-I5: Deprecate then restore round-trips, and both are in the activity log.

## Tool permissions

| Tool | Write? | Roles |
|---|---|---|
| `set_plan`, `update_plan_step`, `post_progress`, `mark_feedback_addressed`, `ask_question`, `create_subtasks` | write | developer, program_manager (doc_author: `post_progress`, `ask_question`) |
| `get_plan`, `get_feedback`, `list_issue_files`, `read_issue_file` | read | all built-in roles |

Deprecating / restoring an issue file has no agent tool — it's human-only (403 for agents and API
keys).

All new routes are mapped in `ros_tools` (guarded by `test_ros_tools_coverage.py`).

## Rollout

- **Order:** D (subtasks, quick win) → A (plan) → B (progress) → C (feedback + questions) → E
  (noise/limits) → F (progress sinks) → issue page UI (Plan card, activity strip, grouped timeline,
  question buttons, rollup) and the Progress tracking settings page.
- **Migration:** one, 0164, covering:
  - the `issue_plan_steps` table;
  - `issues.plan_version` / `plan_updated_at` / `plan_updated_by_id` / `creation_key` plus its
    index;
  - `comments.kind` / `meta` / `addressed_at` / `addressed_by_id`;
  - the `progress_sinks` table (F).

  Additive; existing data unaffected.
- **Status value:** `waiting` is added to `ISSUE_STATUSES` (a VARCHAR, so no enum migration). The
  ready queue treats `waiting` as not ready.
- **Tests:** one pytest per AC, plus the MCP README sync test and tool coverage. The full API suite
  must stay at today's baseline.
- **Deploy:** api + worker + MCP + web.

## Decisions (2026-10-27)

1. **Who gets an agent's question:** `notify` → human assignee → issue author → repo owner.
2. **Plan editing:** v1 is read and comment only for people. They steer through step comments
   (which the agent sees via `get_feedback`), so the agent stays the plan's author.
3. **Where progress goes:** not to Linear/Jira. It goes to configurable progress sinks (F), aimed
   at the separate Progress Tracking product and its MCP server.
