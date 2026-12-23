# The Docstride MCP server

An [MCP](https://modelcontextprotocol.io) server that exposes Docstride (specs, reviews and the
agent development loop) as typed tools. Any MCP-capable agent
(Claude Code, Claude Desktop, custom Agent-SDK agents) can drive spec work through it
without hand-rolling HTTP — auth, gates, and enforcement all stay server-side.

It is a thin wrapper: each tool calls an existing FastAPI endpoint over `httpx`. The API serves it
at **`/mcp`** (streamable HTTP), so there's nothing extra to run: with the Docker stack it's
`http://localhost:4000/mcp`. The code is `apps/api/app/mcp_server.py`.

## Tools

| Tool | Wraps | Purpose |
|---|---|---|
| `list_ready_work` | `GET /tasks/queue` | work items ready to claim |
| `create_task` | `POST /tasks/create` | file a new task / bug / sub-task (discovered work) |
| `get_issue_context` | `GET /agent/context` | spec sections + ACs + ranked context window + instructions |
| `assemble_context` | `POST /context/assemble` | budgeted, trust-ranked retrieval for a free-text query |
| `claim_issue` | `POST /agent/claim-issue` | claim work (claim gate + spec lock); starts round 1 with its first phase in your hands |
| `hand_off` | `POST /agent/hand-off` | finish your phase of the round and pass it on (next phase by default) with what it works from (commit / artifact / PR) |
| `record_artifact` / `list_artifacts` / `read_artifact` | `POST/GET /issues/{n}/builds[/{id}]` | a build or report for the round with provenance (built from which commit / PR, by whom, build number); reads are logged |
| `record_check` / `list_checks` | `POST/GET /issues/{n}/checks` | record a test / verification result (kind, pass/fail, against a build or commit, the AC it verifies); a fail sends the work round again |
| `claim_handoff` | `POST /agent/claim-handoff` | take the phase handed to you, or to your agent role (e.g. Build APK → the builder role) |
| `update_acceptance_criterion` | `POST /agent/update-ac-status` | mark an AC met/waived with evidence |
| `close_work` | `POST /tasks/{id}/close` | close (AC close gate; advances readiness to done) |
| `report_blocker` | `POST /agent/report-blocker` | mark the issue blocked with a reason (a bad spec bounces to needs_rework) |
| `release_claim` | `POST /agent/release` | give up your claim so another agent can take it |
| `list_my_claims` | `GET /agent/claims` | the issues you hold, with lock age and run state |
| `list_document_revisions` / `diff_document_revisions` | `GET /documents/{id}/revisions[/diff]` | a doc's versions; what changed between two |
| `set_plan` / `update_plan_step` / `get_plan` | `PUT/PATCH/GET /issues/{n}/plan` | your plan for an issue; mark steps doing/done |
| `post_progress` | `POST /issues/{n}/progress` | frequent progress updates (quiet; latest shown on the issue) |
| `get_feedback` / `mark_feedback_addressed` | `GET /issues/{n}/feedback` | only what people said since you last checked, plus the feedback items still open (a note's attached files too: .md / .txt arrive as `text`, other files as a `url`) |
| `address_feedback` / `add_feedback` | `POST /issues/{n}/feedback-items[/{id}/address]` | close a feedback item (addressed with the commit / PR / build, or won't fix with why); give one (a feedback type — blocker / should / nit by default — about a build, an AC, a file + line) |
| `ask_question` | `POST /issues/{n}/questions` | ask a person (options); issue waits; answer arrives in `get_feedback` |
| `list_questions` / `answer_question` | `GET /issues/{n}/questions`, `POST …/questions/{id}/answer` | people's questions to you; answer each (open ones block `mark_dev_done`) |
| `get_issue_next` | `GET /issues/{n}/next` | whose turn it is and for what: the open round (phases, who has each, the open hand-off), earlier rounds, owner-tagged to-do ledger, close gate, accountable person |
| `get_issue_team` | `GET /issues/{n}/team` | for a lead agent: every subtask's agent, plan step, latest progress, waiting / blocked / stuck, PRs + rollup |
| `list_issue_files` / `read_issue_file` | `GET /issues/{n}/files`, `GET …/files/{id}/read` | the issue's current input files (+ history, + changed since last look); read one (logged — feeds the PR's "built from" snapshot) |
| `create_subtasks` | `POST /issues/{n}/subtasks` | split an issue into many subtasks at once, safe to repeat |
| `update_section_status` | `PATCH /agent/sections/{id}/status` | set a section's implementation status |
| `attach_artifact` | `POST .../{issues\|releases}/.../assets` → PUT → `/complete` | upload a file artifact (build/log/binary/archive) to an issue or release; optional public link |
| `create_document` | `POST /documents` | create/upload a knowledge or spec document (text/markdown) |
| `request_document_review` | `POST /documents/{id}/request-review` | route a doc into specific people's review queues (the handoff step) |
| `list_review_queue` | `GET /reviews` | the calling identity's review queue — docs routed to them, across repos |
| `list_document_reviewers` | `GET /documents/{id}/reviews` | who a doc is routed to + each reviewer's decision + rollup status |
| `submit_document_review` | `POST /documents/{id}/reviews` | the calling reviewer records approved / changes_requested |
| `get_document_review` | `GET /documents/{id}/comments` | the latest review a person submitted as one batch (many annotated passages at once), grouped into threads with replies, so you apply it all in one revision |
| `wait_for_document_review` | `GET /documents/{id}/comments` (polled) | waits until a reviewer submits a NEW review on a document, then returns it — call it after you publish a spec and ask a human to review it, so their submitted feedback comes straight back to you |
| `list_document_comments` / `add_document_comment` / `resolve_document_comment` | `GET/POST /documents/{id}/comments`, `PATCH …/comments/{cid}/resolve` | a doc's comment threads (open ones on the current version by default — they block approval); reply in a thread; resolve what you've dealt with. Repo docs, or workspace docs via `workspace` |

> This table lists the headline tools. Every tool the server defines is listed below
> (kept in sync with `apps/api/app/mcp_server.py` by `apps/api/tests/test_mcp_readme_tools.py`).

**Retries are safe with `Idempotency-Key`.** Calling the Atlas API directly, send
`Idempotency-Key: <unique string>` on a write (create a task, comment, link a PR…): Atlas applies it
once and a retry with the same key gets the original response back (`Idempotent-Replayed: true`).
Keys last 24 hours and are per API key. Agent keys are also rate-limited (per key, and per write tool);
a 429 carries `Retry-After`.

**Human-only actions** (approve a spec, waive an acceptance criterion, move a protected version
label, supersede, ship a release, decide a proposal) are refused for agents **and for any
request made with an API key** — even a key minted on a person's account. People do those in the
Atlas web app.

### All tools

<!-- tools:start -->
`add_comment`, `add_dependency`, `add_document_comment`, `add_document_reference`, `add_feedback`, `address_feedback`, `advance_approval_run`, `answer_approval_question`, `answer_question`, `ask_approval_question`, `ask_question`, `assemble_context`, `attach_artifact`, `attach_issue_to_milestone`, `attach_issue_to_release`, `check_issue_transition`, `claim_handoff`, `claim_issue`, `close_run`, `close_work`, `create_acceptance_criterion`, `create_document`, `create_folder`, `create_milestone`, `create_note`, `create_proposal`, `create_release`, `create_spec_section`, `create_subtasks`, `create_task`, `decide_proposal`, `delete_acceptance_criterion`, `delete_spec_section`, `diff_document_revisions`, `discard_document_draft`, `extract_spec_sections_from_body`, `find_similar_issues`, `get_approval_run`, `get_document`, `get_document_at_label`, `get_document_review`, `get_document_template`, `get_feedback`, `get_issue`, `get_issue_context`, `get_issue_lifecycle`, `get_issue_links`, `get_issue_next`, `get_issue_team`, `get_milestone_rollup`, `get_note`, `get_plan`, `get_prior_directions`, `get_skill`, `graph_ask`, `graph_conflict_resolve`, `graph_conflicts`, `graph_coverage`, `graph_dedup`, `graph_dedup_merge`, `graph_freshness`, `graph_hotspots`, `graph_impact`, `hand_off`, `heartbeat_run`, `link_commit`, `link_document_to_issue`, `link_issues`, `link_pull_request`, `list_approval_runs`, `list_artifacts`, `list_checks`, `list_document_categories`, `list_document_comments`, `list_document_references`, `list_document_reviewers`, `list_document_revisions`, `list_documents`, `list_folders`, `list_issue_comments`, `list_issue_documents`, `list_issue_files`, `list_issues`, `list_my_claims`, `list_notes`, `list_proposals`, `list_questions`, `list_ready_work`, `list_releases`, `list_repo_members`, `list_review_queue`, `list_skills`, `mark_dev_done`, `mark_feedback_addressed`, `move_document`, `open_run`, `post_progress`, `promote_direction`, `promote_note`, `publish_document_draft`, `query_project_data`, `read_artifact`, `read_issue_file`, `record_artifact`, `record_check`, `reindex_code`, `reject_approval_run`, `release_claim`, `remove_document_reference`, `remove_version_label`, `report_blocker`, `request_document_review`, `resolve_document_comment`, `resume_spec_editing`, `save_carryover`, `search_code`, `set_document_stage`, `set_parent`, `set_plan`, `set_primary_spec`, `set_version_label`, `submit_document_review`, `submit_spec_for_review`, `unlink_document_from_issue`, `update_acceptance_criterion`, `update_acceptance_criterion_text`, `update_document`, `update_issue`, `update_plan_step`, `update_section_status`, `update_spec_section`, `wait_for_document_review`
<!-- tools:end -->

## Connect

Point your MCP client at the API's `/mcp` with your agent key and project:

```json
{
  "mcpServers": {
    "ros": {
      "type": "http",
      "url": "http://localhost:4000/mcp",
      "headers": { "X-API-Key": "${DOCSTRIDE_API_KEY}", "X-GPM-Owner": "alice", "X-GPM-Repo": "demo-project" }
    }
  }
}
```

Give each agent its own key: on your workspace's **Team** page, **Create agent** — a `gpc_...` key
for that agent. A personal key (Settings → Agent Access) also works for agent actions, but can never
perform human-only ones.

Every request goes through an inbound guard: one with no `X-API-Key` / `Authorization` is refused
(401), `MCP_INBOUND_TOKEN` optionally requires a matching `X-MCP-Token`, and each key is rate-limited
(`MCP_RATE_LIMIT_RPM`, default 300/min, + `MCP_RATE_LIMIT_BURST`). `MCP_ENABLED=false` on the API
turns the endpoint off.

## Running it on its own

It can also run as a separate process, from `apps/api` (e.g. stdio for a local agent):

```bash
python -m app.mcp_server                                    # stdio
MCP_TRANSPORT=streamable-http python -m app.mcp_server      # its own HTTP server on $PORT
```

| Var | Default | Notes |
|---|---|---|
| `GPM_API_URL` | this API (`http://127.0.0.1:$PORT`) | base API URL the tools call |
| `GPM_API_KEY` | — | fallback agent key (stdio) |
| `GPM_OWNER` / `GPM_REPO` | — | default project (tools and headers override) |
| `MCP_TRANSPORT` | `stdio` | `stdio` \| `streamable-http` \| `sse` |

## Tests

```bash
cd apps/api && python -m pytest tests/mcp tests/test_mcp_readme_tools.py
```

`tests/mcp/test_mcp_server.py` mocks httpx at the transport layer, so it needs no running backend.
It covers auth-header selection (`gpc_` keys go to `X-API-Key`, JWTs to `Authorization: Bearer`),
path/method/query construction, body serialization and error handling.
`tests/mcp/test_mcp_live_transport.py` runs the real SDK over HTTP against a fake backend.

## Typical loop

`list_ready_work` → `get_issue_context(n)` → `claim_issue(n)` → implement →
`update_acceptance_criterion(...)` per AC (with evidence) → `link_pull_request` →
`mark_dev_done` (a human reviews and closes). On a track with more phases (e.g. implement → build APK →
device test → review) each agent does its phase and calls `hand_off(n, commit=…)`; the next agent
(any agent with that phase's role) calls `claim_handoff(n)`, and the last agent's hand-off goes to the
person. A send-back opens the next round and hands its first phase back to whoever did it.

Hand-off rules the server enforces (a refusal is a 422 that says what's missing):
- An agent can't skip a person's phase or a phase that produces something (`hand_off(phase=…)` past
  one is refused). A person can skip, and the round shows the phase as skipped.
- A phase that produces something can't be left until it has, in this round: an artifact of that kind
  (`record_artifact`) or a passing check of that kind (`record_check`).
- A phase's `requires` means those phases were done in this round.
- A phase marked `after_subtasks` can't be handed to while the issue has open subtasks, and an issue
  can't be closed while any subtask is open.
- `mark_dev_done` hands to the next check: the next phase a person owns or that produces something.
Blocked: `report_blocker(n, reason)`. Stopping
early: `release_claim(n, reason)`. If `get_issue_context` reports `spec_drift`, read your pinned
version (`get_document(revision_number=…)`) and ask a human before using the newer one.
