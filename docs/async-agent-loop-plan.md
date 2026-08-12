# Async human-in-the-loop + out-of-process agent runtime

> Design for the **collect → author → ratify** loop from `decision-graph-plan.md`, specifically the
> hard parts: an agent that (1) is **triggered by an event** (e.g. `@mention`), (2) **asks a human
> and suspends** until they reply on Slack, (3) **resumes**, captures the reply as Evidence, and
> authors a proposal — and can do all of this while **running out of our process**.

## Goal & the two hard properties

The @mention path today is a **one-way notification** (`mentions.notify_mention_slack` fires a
fire-and-forget DM; the reply is never ingested). This turns it into a real loop, with two
properties that must hold together:

1. **Async human-in-the-loop.** The agent cannot block waiting for a Slack reply that lands minutes
   or hours later. It **suspends** (state persisted) on "ask" and a **later inbound event resumes**
   it. Not a held thread — a durable callback.
2. **Out-of-process capable.** Because loop state lives in the **record**, not the agent's memory,
   each step is a fresh, re-entrant invocation keyed by a correlation id. So the runner can be a
   hosted worker, a standalone service, the ROS orchestrator, or the PM's Cursor/Claude Code.

## What already exists (the substrate — do not rebuild)

- **Agent control-plane** (spec 6162984c): `AgentDefinition` (workspace-scoped binding — `key`,
  `role_key`, `prompt_key`, `skill_slugs`, `model`, `tool_policy`, `runtime` ∈ `spec_agent |
  spec_planner | agent_task | langgraph`, `enabled`) + `AgentRole` (named **ros-MCP capability
  allow-lists**). **Execute-not-release is already enforced here**: human-only actions (close /
  approve / waive / release / force-unlock) are never capabilities, and runtime writes pass the ros
  MCP human gates whatever a role grants. This *is* the "configure an agent" surface.
- **`AgentRun`** (`agent_runs`): run/trace record — `status`, `session_source` (`claude_cli | mcp |
  web | automation`), `agent_user_id`, `agent_name`, `runtime`, `engine_input`, `output_data`,
  workspace/repo/issue scoping, `spec_revision_id` pinning. The suspend/resume state extends this.
- **`event_bus.emit(...)`**: already fires `comment_added`, `issue_created`, `review_requested`,
  `signoff_requested`, `document_revised`, `issue_assigned`, … — the trigger substrate.
- **Slack**: outbound DM works (`slack_api.post_message`, `slack_install.bot_token_for_workspace`);
  the inbound Events endpoint `POST /connectors/slack/events` (`support._handle_slack`) already does
  signature verification + per-team secret resolution — but only routes **channel** intake
  (`message.channels|groups`).
- **Mentions**: `Mention`, `sync_mentions`, `notify_mention_slack`.
- **Evidence** (decision-graph increment 4): the object a captured reply becomes.

## Gaps to build

| # | Gap | Note |
|---|---|---|
| 1 | **Event → agent trigger binding** | `event_bus` fires, but nothing maps an event to a registered agent. Add `AgentTrigger`. |
| 2 | **Out-of-process delivery** | `runtime` has `langgraph` but no generic external push/pull delivery + creds. |
| 3 | **Async ask/suspend/resume** | No pending-ask record; `AgentRun.status` has no `awaiting_human`. |
| 4 | **Slack DM ingestion + correlation** | Not subscribed to `message.im`; no `im:history` scope; no DM→ask matching. |
| 5 | **Reply → Evidence → resume** | The captured answer must become Evidence and re-dispatch the agent. |

## The loop (suspend/resume contract)

```
event fires (e.g. mention_created / decision_opened)
  → dispatcher matches AgentTrigger(s) → invoke agent (push webhook OR enqueue for a pull agent)
       AgentRun row: status=running
  → agent works; needs a human answer → calls ros MCP tool  ask_human(subject_ref, question, ask_user)
       → creates PendingAsk (correlation_token), posts Slack DM, AgentRun.status = awaiting_human
       → the invocation RETURNS (out-of-process: nothing is held open)
            … minutes/hours later …
  human replies on Slack
  → /connectors/slack/events (message.im) → match PendingAsk → PendingAsk.status=answered
       → create Evidence(collected_via='slack_reply', pending ratification), attach to subject_ref
       → emit human_answered → resume dispatch: invoke the SAME agent with {correlation_token, answer}
       → AgentRun.status = running
  → agent AUTHORS the resolving artifact (draft decision / evidence link / spec edit) as a PROPOSAL
  → human ratifies (existing gate) → AgentRun.status = completed
```

Key invariant: **the agent holds no state between `ask_human` and `human_answered`.** Everything
needed to resume (subject, prior context handle, correlation) is on `PendingAsk` + `AgentRun`, so
the resume invocation can hit a *different* process/host than the one that asked.

## Data model (additive)

**`agent_triggers`** — bind an emitted event to a registered agent.

| col | type | note |
|---|---|---|
| `id` | uuid | |
| `workspace_id` | uuid → workspaces | tenant scope |
| `event_key` | str | e.g. `mention_created`, `decision_opened`, `comment_added` |
| `agent_key` | str | → `agent_definitions.key` (workspace-scoped) |
| `filter` | jsonb | optional match (e.g. only mentions on a `decision`) |
| `enabled` | bool | |

**`agent_pending_asks`** — one outstanding question awaiting a human.

| col | type | note |
|---|---|---|
| `id` | uuid | |
| `run_id` | uuid → agent_runs | the suspended run to resume |
| `workspace_id` | uuid | tenant scope |
| `subject_type` / `subject_id` | str / uuid | what this asks about (decision / mention / issue / requirement) |
| `asked_user_id` | uuid → users | who we asked |
| `channel` | str | `slack` (future: email, in-app) |
| `slack_channel_id` | str | the IM channel we posted to |
| `slack_message_ts` | str | ts of our DM → primary correlation for a threaded reply |
| `correlation_token` | str | opaque; carried on Block Kit interactivity `callback_id` |
| `question` | text | |
| `status` | str | `pending | answered | expired | canceled` |
| `answer` | text | captured reply |
| `answered_at` | timestamptz | |
| `expires_at` | timestamptz | optional TTL → `expired` + agent nudged |

- `AgentRun.status` gains **`awaiting_human`**.
- Every new object gets a `kb.*` view (design principle 4) so the Product Agent can count/act on
  open asks.

## Slack DM ingestion + correlation (gap 4 — the fiddly part)

**Reachability changes (require re-install):**
- Add bot scope **`im:history`** (read DM messages). `im:write`/`chat:write` already added.
- Subscribe bot event **`message.im`** (today only `message.channels|groups`).
- Add an **Interactivity request URL** if we use Block Kit (recommended below).

**Correlation — a DM reply carries no link to our ask by default.** Strategy, best → fallback:
1. **Block Kit interactivity (recommended, deterministic).** Post the ask with an **"Answer" button**;
   clicking opens a modal whose `callback_id = correlation_token`. The submission maps 1:1 to the
   `PendingAsk`. No guessing.
2. **Threaded reply.** We store `slack_message_ts`; if the user replies **in-thread**, the event's
   `thread_ts` matches → exact.
3. **Free-text DM fallback.** Match to the **most-recent open `PendingAsk`** for `(workspace,
   slack_user)`. If **>1** open → post a disambiguation (buttons: "which are you answering?").

**Handler:** extend `support._handle_slack` (reuse its signature verify + `signing_secret_for_team`)
with a DM branch: `message.im` (and `view_submission` for the modal) → resolve workspace by
`team_id` → resolve `slack_user` → email/`Mention`/token → `PendingAsk`. **Idempotency**: dedupe on
Slack `event_id` (Slack retries). Ignore bot echoes (`bot_id`) and messages with no open ask.

## Agent registration & delivery (gap 1–2 — "configure an out-of-process agent")

> **Superseded / primary design:** external agents are now **customer-hosted pipelines bound to
> commands + events, returning outcomes async as proposals** — see **`external-pipelines-plan.md`**.
> The sketch below is the earlier, hosted-worker framing; the external-pipelines doc is the one to
> build against (it makes the scoped-key **enforcement** a hard prerequisite, which this section
> understated).

Extend the existing `AgentDefinition` binding rather than a new registry:

- **`runtime = 'external'`** (new value in `AGENT_RUNTIMES`) for an out-of-process agent.
- **`delivery` (jsonb)** on the definition: `{ mode: 'push' | 'pull', endpoint_url?, queue? }`.
- **Credential** (encrypted, reuse `core.crypto.encrypt_secret`): a per-agent **API key** (the agent
  calls our API/MCP) and, for `push`, a **webhook signing secret** (we HMAC the envelope).

**Delivery depends on where it runs:**

| Host | Mode | Mechanism |
|---|---|---|
| Hosted worker / standalone service | **push** | we `POST` a signed event envelope to `endpoint_url`; agent processes, calls back via ros MCP / API |
| ROS orchestrator | push | same, orchestrator fans out to roles |
| Client-side (Cursor / Claude Code) — can't receive inbound calls | **pull** | agent polls `GET /agent/work` (claim → process → `POST /agent/work/{id}/result`); resume items land in the same queue keyed by `correlation_token` |

**Envelope (push and pull carry the same shape):**
```json
{ "kind": "invoke" | "resume", "run_id": "...", "correlation_token": "...",
  "event": { "key": "mention_created", "subject_type": "decision", "subject_id": "..." },
  "answer": "…on resume only…", "workspace": "acme", "issued_at": "…" }
```

## Governed write path (the security boundary)

This is why out-of-process *can* be safe — but note the correction:
- An external agent authenticates with its **scoped API key**. Its capabilities are meant to be its
  `AgentRole` / `tool_policy` (**ros-MCP allow-list**) — but that allow-list is **NOT enforced
  today**: a `gpc_` key currently authenticates as a **full-access `User`** (`middleware/auth.py`,
  `members.py`), with no binding to any `AgentDefinition`. Enforcing it — key→definition binding +
  allow-list check + tenant scope + proposals-only — is a **prerequisite**, not a given. See
  `external-pipelines-plan.md` §Enforcement.
- Writes should go through the **ros MCP** and land as **proposals pending ratification** — execute,
  never release. Human-only actions aren't *exposed* as tools (a coarse gate), but the **per-agent
  allow-list still needs the enforcement above** before external hosts are actually contained.
- Webhook envelopes are HMAC-signed; pull results are authenticated by the agent key; Slack inbound
  keeps its signature check. Tenant-scoped tools (the `kb.*` views) prevent cross-tenant reads.

## Staged delivery

1. **Ask/suspend/resume core.** `agent_pending_asks` + `AgentRun.status='awaiting_human'`; ros MCP
   `ask_human` tool; `human_answered` event; resume dispatch. In-process worker only. `kb.pending_asks`.
   → **Detailed implementation spec: `async-agent-loop-increment-1.md`** (migration 0105, model,
   `services/pending_asks.py`, the create/answer/inbox API, the `ask_human` tool signature, tests).
2. **Slack DM ingestion.** `im:history` scope + `message.im` subscription + Block Kit "Answer"
   modal + the `_handle_slack` DM branch + idempotency. Upgrades `@mention` from notify → capture.
   Reply becomes **Evidence** (reuses decision-graph increment 4).
3. **Event triggers.** `agent_triggers` + a dispatcher subscribed to `event_bus`; wire
   `mention_created` (add the emit in `sync_mentions`) and `decision_opened` to a default agent.
4. **External delivery.** `runtime='external'`, `delivery` push/pull, per-agent key + webhook signing;
   `GET /agent/work` + result endpoints for pull; signed webhook for push. Now the *same* loop runs
   out-of-process.
5. **Config surface.** Extend the Agents control-plane UI: bind triggers, choose runtime/delivery,
   issue/rotate the agent key. Human-only to configure (as today).

## Open questions

- **Correlation default:** ship Block Kit interactivity first (deterministic) or lean on
  thread_ts + most-recent-open (less UI, more ambiguity)? Lean **Block Kit**.
- **Resume delivery to client-side agents:** pull-only, or also a lightweight local relay so
  Cursor/Claude Code can be "pushed" to? Start **pull-only**.
- **Ask fan-out / quorum:** one asked user per `PendingAsk`, or ask N and resume on first/most/all?
  (Mirrors the decision-graph "approver policy" open question.)
- **TTL on an unanswered ask:** auto-expire → agent proceeds with an assumption (flagged low-confidence)
  vs. park the run indefinitely.
- **Proposal representation:** shared with the decision-graph plan's write-path open question — one
  `pending`/`draft` choke point where execute→release is enforced regardless of which host wrote it.
