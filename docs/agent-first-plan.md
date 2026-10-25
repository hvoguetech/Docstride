# Agent-first Atlas — plan

**Goal.** Agents do the day-to-day product work — write and revise documents, create and update
issues, move work through its stages — while humans supervise, approve and stay accountable.

**Principle (unchanged): accountability sits with humans.** An agent may do anything that *executes*
work (draft, edit, submit for review, claim, record evidence, link, comment, report a blocker). Anything
that *releases* work or *assigns responsibility* stays human-only: approve a spec / request changes,
waive an acceptance criterion, final approval of an approval run, decide a proposal, create/lock/ship a
release, force-unlock, supersede/deprecate. Nothing in this plan moves one of those to agents.

Findings come from a code survey on 2026-10-24 (MCP surface + governance); refs are to this repo.

---

## Phase 0 — unblock the agent loop (build now)

### P0.1 Tool enforcement covers the whole MCP surface

*Problem.* `AGENT_TOOL_ENFORCEMENT` defaults to `enforce` (core/config.py), and a bound agent's write is
refused unless its route maps to an allow-listed tool (`services/ros_tools.py`, `services/agent_authz.py`).
23 write routes the MCP server already calls are unmapped, so these tools 403 for every bound agent:
`close_work`, `update_document`, `move_document`, `create_folder`, `remove_document_reference`,
`link_document_to_issue`, `set_primary_spec`, `unlink_document_from_issue`, `request_document_review`,
`submit_document_review`, `create_milestone`, `attach_artifact`, `create_note`, `promote_note`,
`decide_proposal`, `reindex_code`, `graph_ask` (a POST read), `graph_dedup_merge`,
`graph_conflict_resolve`, `open_run`, `heartbeat_run`, `close_run`.

*Change.*
- Map every MCP route to its tool name. Run telemetry (`open_run`/`heartbeat_run`/`close_run`) and the
  issue `view` beacon go in `BASELINE` (plumbing every agent needs). `graph_ask` is a read tool.
- A guard test parses `apps/mcp/server.py` and fails if any `_request(...)` write is unmapped — new
  tools can't silently ship broken again.
- Role capabilities catch up with the tools: `developer` gains document linking and notes (closing is
  unchanged — the role is documented as "cannot close"); `program_manager` gains milestones, document
  linking, notes and review requests; a new **`doc_author`** role covers writing documents end to end.

*Acceptance.* Guard test passes and lists zero unmapped writes; existing enforcement tests pass; a bound
`doc_author` agent can create → revise → link → request review a document under `enforce`.

### P0.2 Agents can draft, publish and move a spec through its stages

*Problem.* Agent edits always go live (`agent.py` revision writes `current_revision_id`). Draft,
publish, discard, submit-for-review and resume-editing are human-JWT-only, though submitting for review
is explicitly agent-allowed by the accountability rule.

*Change.*
- `update_document` / agent revision accepts `draft: true` → stages the working draft exactly like a
  human autosave (no KB/readiness change until publish).
- API-key access (and MCP tools) for: publish draft, discard draft, submit for review (draft →
  in_review), resume editing (needs_rework → draft). Approve / request-changes stay human-only.
- Verified (not a gap): visual blocks (```mermaid/```datamodel/```mockup/```excalidraw) written by an
  agent survive — `content_text` is stored verbatim and the editor/read view load from it. Add a
  regression test.

*Acceptance.* An agent can write a draft, publish it, submit the spec for review; approve still 403s
for agents; tests for each.

### P0.3 MCP tools reach full issue/document fidelity

- `update_issue`: labels (by name, error on unknown), assignees, type, release, groups, milestone,
  `expected_version`; fix the misleading `in_progress` example (state is `open`/`closed`; board status
  moves via claim / mark_dev_done / report_blocker, or the new `set_issue_status`).
- `create_task`: stop silently dropping type/parent/spec in rich-field mode; report unknown labels.
- `link_document_to_issue(revision_number=…)` — version pinning; `list_issue_documents` shows pins.
- New tools: `list_issue_comments`, `check_issue_transition` (gate preview), `get_issue_lifecycle`,
  `update_spec_section` / `delete_spec_section`, `update_acceptance_criterion_text`,
  `get_document_template` (structure for a document type), `create_document(category, product_id)`.
- Errors: `_request` returns `{error, status, message}` with pydantic 422s flattened to readable text.

### P0.4 Agent writes emit events; bead close respects the lock

- `tasks/create` and `tasks/{id}/close` (beads routes behind `create_task` / `close_work`) emit
  `issue_created` / `issue_closed` like the issue routes, so automations and command triggers fire.
- Bead close requires the agent to hold the issue's lock (parity with `PATCH /issues/{n}`).

### Phase 0 status — built (branch `feat/agent-first-p0`)

- **P0.1** done. 23 routes mapped (incl. 3 `attach_artifact` init paths); run telemetry in BASELINE.
  Guard `tests/test_ros_tools_coverage.py`: every MCP write mapped, every mapped route exists in the
  API, and no built-in role/agent grants a tool without the tools its calls need (it caught
  `architecture_planner` lacking `create_release`). New role `doc_author`; `developer`,
  `program_manager`, `spec_writer` extended; settings UI capability catalog updated.
- **P0.2** done. `update_document(draft=True)` stages through the human draft path; publish / discard /
  submit-for-review / resume-editing take agent keys (publish & discard keep the agent edit gate);
  approve stays human. Visual blocks verified to survive (regression test).
- **P0.3** done. `update_issue` full field set + add/remove labels, strict name resolution;
  `create_task` applies type/assignees/parent/spec in every mode (plain-mode `spec_id` was accepted but
  ignored before); issue `type` added to the API (create + update, audited `type_changed`); version
  pinning on `link_document_to_issue`; new tools `update_spec_section`, `delete_spec_section`,
  `update_acceptance_criterion_text`, `get_document_template`, `list_issue_comments`,
  `check_issue_transition`, `get_issue_lifecycle`, `list_repo_members`; readable `message` on errors.
  Also closed a gap: creating a document with `supersedes_id` retired the old one for any caller —
  now human-only, like `/supersede`.
- **P0.4** done. Bead create/close emit `issue_created` / `issue_state_changed` / `issue_closed`
  (with `actor.user_type`); bead close requires an agent to hold the lock (both close doors).

---

## Phase 1 — trust: humans can see, review and undo agent work

- **Attribution:** `run_id` + `actor_type` on `issue_events` and `document_revisions`; agent badge in the
  issue timeline, document history and the "what changed" banner; filter "agent changes".
- **Review before go-live (policy):** workspace setting "agent edits land as drafts / suggestions";
  an **Agent changes** inbox listing pending agent drafts with publish / discard.
- **Undo:** revert an issue field/state change from its event (documents already revert).
- **Durable notifications:** replace the in-memory store (`services/notifications.py`) with a table;
  daily digest of agent activity.
- **Stale runs release locks:** the run reaper frees issue locks held by a stale run.

## Phase 2 — orchestration: agents are triggered by events

- Durable event log (outbox table) behind `event_bus`, with retries, `actor.user_type` in payloads and
  a self-trigger/loop guard; agent subscriptions (webhook / queue / MCP poll).
- Automations gain a **Run agent** action; user-defined schedules (cron) for agents.
- `Idempotency-Key` on agent writes (create_task, add_comment, create_document, link).

## Phase 3 — safety hardening

- Per-agent-key and per-tool rate limits; LLM budgets on by default and covering MCP clients.
- Enforce the OpenFGA delegation ceiling (`fga.check_as_agent` is never called today).
- Retire unbound agent keys (full workspace access, grandfathered); key expiry; enforcement fails
  closed for writes.
