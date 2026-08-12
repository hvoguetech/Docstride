# External pipelines via bound commands (customer-hosted crews)

> **Direction:** stop building agent *orchestration* in-app. Make the app the **governed substrate**
> — the durable model (decisions/specs/issues/evidence), the ros MCP tools, triggers, and the
> human-ratify gate — and let **customer-hosted** pipelines (CrewAI / LangGraph / anything) be the
> compute. A pipeline is **bound to a command and/or event**, invoked with a context envelope, and
> **returns its outcome asynchronously** as a **proposal pending ratification**.
>
> Decisions locked: **async callback** return · triggers = **command AND event** · hosting =
> **customer-hosted** (register an endpoint for push, or poll a work-queue for pull).

## Why (and what it replaces)

The in-app pipeline runtime is thin and not worth maintaining against mature frameworks:
`run_engine`'s `langgraph` runtime is a **not-implemented scaffold** (`run_engine.py:260-277`); the
`AgentDefinition` registry only *partially* drives behavior (engine/model/prompt on the pipeline
path) and its **tool allow-list is not enforced** at the ros boundary (a `gpc_` key authenticates as
a full-access `User` — `middleware/auth.py:57-64`, `members.py:255-275`). So:

- **Retire** the in-app orchestration as the primary path: `pipeline_executor`, the
  `spec_agent | spec_planner | agent_task | langgraph` runtimes, and the in-app pipeline builder.
  (Keep one in-process runtime only if we still want a zero-setup default; otherwise remove.)
- **Repurpose** the Agents registry from "pick an in-app runtime/model" → the **external-agent +
  command registry** (endpoint/delivery, scoped key, allowed tools, bound commands/events).
- **Keep + harden** the moat: the decision graph, the **ros MCP** read/propose tools, the
  **proposals** sink, the **pending-asks** ask-human loop, and the **human ratify gate**.

This supersedes async-agent-loop increments 4–5 (external delivery + registration) and promotes them
to the primary architecture; it also **corrects** those docs where they state the registry already
enforces execute-not-release — it does **not** yet (see Enforcement below).

## The contract: bind → invoke → return (→ ask-human)

```
BIND     customer registers a crew (endpoint or pull) + gets a scoped key + declares allowed tools,
         then binds it to a COMMAND (/decompose) and/or an EVENT (decision_opened).
INVOKE   on command or event → we send an envelope {correlation_token, context ids, inputs}:
           • push  → signed webhook to the crew's endpoint
           • pull  → the crew polls GET /agent/work and claims it
         an AgentRun row is opened (runtime='external', status=running) for observability.
RETURN   crew runs on its own infra, pulls context via our MCP/API (allow-list enforced),
         then POSTs its OUTCOME back keyed by correlation_token → lands as a PROPOSAL (pending).
         AgentRun → completed. Human ratifies the proposal (existing gate).
ASK      if the crew needs a human mid-run → ask_human (MCP) → pending_ask, AgentRun=awaiting_human,
         the invocation ENDS; on the human reply we RE-INVOKE the crew (resume) with the answer.
```

Commands are the public interface; the crew is the implementation; **every outcome is a proposal**,
never a direct commit.

## Data model (additive; repurposes the registry)

**`external_agents`** — a registered customer crew (extends/replaces the "external" slice of
`AgentDefinition`).

| col | note |
|---|---|
| `id`, `workspace_id` | tenant scope |
| `name`, `description` | |
| `delivery_mode` | `push \| pull` |
| `endpoint_url` | push target (null for pull) |
| `signing_secret_enc` | HMAC secret we sign push envelopes with (customer verifies it's us) |
| `api_key_hash` | the **scoped** `gpc_` key the crew authenticates to us with (hashed) |
| `allowed_tools` | ros tool allow-list — **ENFORCED** (see below) |
| `enabled` | |

**`commands`** — a named, invocable unit bound to an external agent.

| col | note |
|---|---|
| `id`, `workspace_id` | |
| `slug` | e.g. `decompose`, `plan`, `research` (invoked as `/decompose`) |
| `title`, `description` | |
| `input_schema` | JSON schema for the command's inputs (validated on invoke) |
| `external_agent_id` | → `external_agents` |
| `enabled` | |

**`command_triggers`** — optional event bindings (the "event" half).

| col | note |
|---|---|
| `command_id` | → `commands` |
| `event_key` | `event_bus` event (`decision_opened`, `mention_created`, …) |
| `filter` | jsonb match (e.g. only decisions of type X) |

**Reuse:** `AgentRun` (`runtime='external'`, `agent_key`, `status`) for observability; `pending_asks`
(async-loop inc. 1) for ask-human; the `proposals` table as the outcome sink.

## Invoke (push + pull)

Both carry the same envelope:
```json
{ "kind": "invoke" | "resume", "command": "decompose", "trigger": "command" | "event",
  "correlation_token": "…", "run_id": "…", "workspace": "acme",
  "context": { "type": "spec", "id": "…" }, "inputs": { … }, "answer": "…on resume…",
  "issued_at": "…" }
```
- **push** — `POST endpoint_url` with header `X-Signature: hmac-sha256(signing_secret, body)`; the crew verifies, 202s, works async.
- **pull** — crew calls `GET /agent/work?agent=<key>` (long-poll/claim) → same envelope; `POST /agent/work/{id}/ack`.
- Customer-hosted reality: **pull is the safe default** (works behind a firewall, no inbound exposure); push is opt-in for crews that can host a public endpoint.

## Return / outcome (async callback)

The crew posts its result — via a ros MCP tool (`submit_outcome`) or `POST /proposals` — keyed by
`correlation_token`:
```json
{ "correlation_token": "…", "kind": "decomposition_plan" | "decision_draft" | "spec_edit" |
  "evidence" | "measurement_result", "payload": { … }, "rationale": "…", "result_id": "…idempotency…" }
```
- Lands as a **proposal** (`status=pending`) — reusing `PROPOSAL_KINDS` and the existing
  `POST /proposals/{id}/decide` human-only accept/reject + `proposal_apply` enactment. (We add apply
  handlers for the outcome kinds that don't have one yet — today only `decomposition_plan` enacts.)
- **Idempotent** on `(correlation_token, result_id)` — customer retries can't double-post.
- Closes the `AgentRun` (`completed`, tokens/outcome recorded) so external runs show on the **Runs** tab.

## Enforcement — the hard prerequisite (must ship first)

Inviting customer crews to call in makes the **scoped-key** gap load-bearing. Today a `gpc_` key = a
full-access user. For this architecture we **must**:

1. **Bind the key → its `external_agents` row** at auth time (not a bare full-access `User`).
2. **Enforce `allowed_tools`** at the ros/API boundary: a call to a tool not in the allow-list → 403.
3. **Tenant-scope** every read/write to the agent's `workspace_id` (the `kb.*` views already do this
   for reads; writes must be checked too).
4. **Proposals-only writes** — the key may call read tools + `ask_human` + `submit_outcome`; it may
   **not** hit human-only actions or direct-commit endpoints. Execute, never release.
5. **Transport auth** — HMAC-signed push envelopes; scoped-key auth on pull + `submit_outcome`;
   idempotency; per-agent rate limits; short-lived / rotatable keys.

Without (1)–(4), "customer-hosted crew with a scoped command" is a full-access backdoor. This is the
same `tool_policy`-enforcement gap flagged during the registry trace — now a blocker, not a nicety.

## Ask-human mid-run

The crew calls the `ask_human` ros tool (async-loop inc. 1): creates a `pending_ask`, sets its
`AgentRun` to `awaiting_human`, and the invocation **ends**. On the human's reply (Slack, inc. 2, or
in-app), we **re-invoke** the crew with `{kind:'resume', correlation_token, answer}`. So crews are
written **resumable** (one-shot-with-optional-resume), not blocking — CrewAI's built-in *synchronous*
human-input doesn't fit an async Slack reply, so the "ask → end → resume" shape is the contract.

## Triggers

- **Command** — invoked from the UI (a Commands surface / palette), Slack slash-command, or an MCP
  tool. Validates `input_schema`, opens an `AgentRun`, dispatches per delivery mode.
- **Event** — a dispatcher subscribes to `event_bus`; on a bound `event_key` (matching `filter`) it
  invokes the command's crew. Reuses the existing emits (`decision_opened` [new], `mention_created`
  [new], `issue_created`, `review_requested`, …).

## CrewAI reference adapter (what a customer writes)

A thin adapter (we ship an SDK + example):
1. **Receive** the envelope — a webhook handler (push) or a poll loop (pull).
2. **Authenticate to us** with the scoped key; **pull context** via our MCP (CrewAI supports MCP
   tools) or REST — only the allowed tools resolve.
3. **Run the crew.** If it needs a human → call `ask_human` and **return** (end this invocation).
4. **Post the outcome** via `submit_outcome` (→ proposal). Handle `resume` envelopes by continuing
   with the provided `answer`.

## Staged delivery

1. **Scoped-key enforcement** (prerequisite) — key→agent binding, `allowed_tools` check, tenant
   scope, proposals-only. Nothing external ships before this.
   → **Detailed spec: `agent-tool-enforcement-increment-1.md`** (User binding migration,
   `services/agent_authz.py`, the central `TOOL_ROUTES` map + one global dependency, scoped-key
   minting, `warn`→`enforce` rollout, tests).
2. **Registry** — `external_agents` + `commands` (+ `command_triggers`); repurpose the Agents page
   into "register a crew + bind commands"; issue/rotate scoped keys + signing secrets.
3. **Invoke + return** — pull work-queue (`GET /agent/work`) + push webhook; `submit_outcome` →
   proposal; `AgentRun` lifecycle; idempotency. (Async callback.)
   → **SHIPPED (pull path):** `commands` + `command_invocations` tables (0106); owner-only register
   + invoke on `/workspaces/{slug}/commands`; crew transport `GET /agent/work` · `POST
   /agent/work/{id}/claim` · `POST /agent/outcomes` → governed proposal (auth'd by the scoped key,
   BASELINE-exempt from tool-confinement). The "external agent" is the minted scoped agent-user, so
   no separate `external_agents` table. **Deferred:** push webhook + `AgentRun` lifecycle rows.
4. **Event triggers** — `command_triggers` + the `event_bus` dispatcher; add `decision_opened` /
   `mention_created` emits.
   → **SHIPPED (0107):** `command_triggers` (event_key + optional filter) + a dispatcher registered on
   the event bus (`command_dispatch.on_event`) that auto-invokes bound commands in the event's
   workspace; owner-only trigger CRUD. **Push delivery** also shipped: `commands.delivery_mode='push'`
   + `endpoint_url` + encrypted `signing_secret` → a HMAC-signed (`X-Signature`) envelope POSTed on
   invoke. Trigger events wired to the existing emits; `decision_opened`/`mention_created` emits are
   still TODO.
5. **Ask-human** — integrate `pending_asks` (async-loop inc. 1) into the resume path.
6. **CrewAI adapter + docs** — reference crew, SDK, and the customer setup guide.
7. **Retire** the in-app pipeline_executor + runtimes + builder.

## Open questions

- **Outcome → proposal-kind mapping & apply handlers** — which outcome kinds auto-enact on accept vs.
  record-only? (Today only `decomposition_plan` enacts.)
- **Timeouts / retries / dead-letter** — a customer endpoint that never returns: TTL on the `AgentRun`,
  retry policy for push, visibility of stuck external runs.
- **Command input schema versioning** — evolving `input_schema` without breaking bound crews.
- **Key model** — one scoped key per external agent vs. per (agent, command); rotation + revocation UX.
- **Observability** — how much of the crew's internal steps we surface on Runs (just start/asks/outcome,
  or a richer trace the crew reports).
