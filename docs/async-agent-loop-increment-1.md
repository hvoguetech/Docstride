# Increment 1 — Ask / suspend / resume core (implementation spec)

> First increment of `async-agent-loop-plan.md`. Delivers the durable primitive: an agent can
> **ask a human**, the run **suspends**, and a later **answer** **resumes** it — all **in-process**
> (no Slack ingestion, no external delivery yet; those are increments 2 & 4). After this, `@mention`
> is unchanged; what's new is a first-class "agent question awaiting a human answer" object with a
> resume path, answerable in-app (and, from increment 2, in Slack).

## Scope

**In:** `agent_pending_asks` table + model; `services/pending_asks.py`; repo-scoped create/answer/list
API; a `GET /me/asks` inbox; the ros MCP `ask_human` tool; `AgentRun.status='awaiting_human'`;
`human_answered` event + resume dispatch wired to the **`agent_task`** runtime as the reference; an
**outbound** Slack DM that links to the in-app answer surface; `kb.pending_asks` view; tests.

**Out (later increments):** Slack DM **ingestion** / Block Kit correlation (inc. 2); `agent_triggers`
event→agent binding (inc. 3); `runtime='external'` push/pull delivery (inc. 4); turning an answer
into a first-class **Evidence** row (arrives with decision-graph inc. 4 — until then the answer lives
on the ask and is passed to resume).

## Data model

New table `agent_pending_asks`. `AgentRun.status` gains the value `awaiting_human` (it's already a
free `String(32)` — **no migration for the column**, just a new value + transitions).

### Migration `0105` (down_revision `0104`)

```python
"""Async human-in-the-loop: agent_pending_asks + kb.pending_asks view.

Revision ID: 0105
Revises: 0104
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID, JSONB

revision = "0105"
down_revision = "0104"
branch_labels = None
depends_on = None

_REPO = "NULLIF(current_setting('app.repo_id', true), '')::uuid"
_WS = "NULLIF(current_setting('app.workspace_id', true), '')::uuid"


def upgrade() -> None:
    op.create_table(
        "agent_pending_asks",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        # The suspended run to resume (null = standalone ask: answerable, but nothing to resume).
        sa.Column("run_id", UUID(as_uuid=True),
                  sa.ForeignKey("agent_runs.id", ondelete="SET NULL"), nullable=True, index=True),
        sa.Column("workspace_id", UUID(as_uuid=True),
                  sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("repository_id", UUID(as_uuid=True),
                  sa.ForeignKey("repositories.id", ondelete="CASCADE"), nullable=True, index=True),
        # What the question is about (decision | mention | issue | requirement | document | free).
        sa.Column("subject_type", sa.String(40), nullable=True),
        sa.Column("subject_id", UUID(as_uuid=True), nullable=True),
        # Who we asked. asked_user_id when resolved; asked_email is the pre-resolution fallback.
        sa.Column("asked_user_id", UUID(as_uuid=True),
                  sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True),
        sa.Column("asked_email", sa.String(320), nullable=True),
        sa.Column("asked_by_id", UUID(as_uuid=True),
                  sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),  # agent's identity user
        sa.Column("channel", sa.String(20), nullable=False, server_default="slack"),
        sa.Column("slack_channel_id", sa.String(64), nullable=True),   # IM channel we posted to (inc. 2)
        sa.Column("slack_message_ts", sa.String(32), nullable=True),   # our DM ts → thread match (inc. 2)
        sa.Column("correlation_token", sa.String(64), nullable=False, unique=True, index=True),
        sa.Column("question", sa.Text, nullable=False),
        sa.Column("context", JSONB, nullable=True),      # opaque snapshot the resume needs
        sa.Column("status", sa.String(16), nullable=False, server_default="pending", index=True),
        sa.Column("answer", sa.Text, nullable=True),
        sa.Column("answered_by_id", UUID(as_uuid=True),
                  sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("answered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    # Fallback correlation (inc. 2) + the human's inbox both want "open asks for a user, newest first".
    op.create_index("ix_pending_asks_user_status",
                    "agent_pending_asks", ["asked_user_id", "status", "created_at"])

    # kb view — read-only, tenant-scoped, security-barrier, usernames denormalized (matches 0101).
    op.execute(f"""
        CREATE OR REPLACE VIEW kb.pending_asks WITH (security_barrier=true) AS
        SELECT pa.id, pa.run_id, pa.workspace_id, pa.repository_id,
               pa.subject_type, pa.subject_id,
               pa.asked_user_id, u.username AS asked_username,
               pa.channel, pa.status, pa.question, pa.answer,
               pa.created_at, pa.answered_at, pa.expires_at
        FROM agent_pending_asks pa
        LEFT JOIN users u ON u.id = pa.asked_user_id
        WHERE pa.repository_id = {_REPO} OR pa.workspace_id = {_WS};
    """)
    op.execute("""
        DO $$ BEGIN
            GRANT SELECT ON kb.pending_asks TO kb_readonly;
        EXCEPTION WHEN undefined_object OR insufficient_privilege OR others THEN
            RAISE NOTICE 'grant kb.pending_asks skipped: %', SQLERRM;
        END $$;
    """)


def downgrade() -> None:
    op.execute("DROP VIEW IF EXISTS kb.pending_asks;")
    op.drop_index("ix_pending_asks_user_status", table_name="agent_pending_asks")
    op.drop_table("agent_pending_asks")
```

### Model — `app/models/agent_pending_ask.py`
`AgentPendingAsk(Base)` mirroring the columns above; `STATUSES = ("pending","answered","expired",
"canceled")`; relationships to `run` (`AgentRun`), `asked_user`, `answered_by` (all `User`/run).
Register it in `app/models/__init__.py` so alembic autogen + `Base.metadata` see it.

## Service — `app/services/pending_asks.py`

```python
def create(db, *, workspace_id, repository_id=None, run_id=None, question,
           subject_type=None, subject_id=None, asked_user_id=None, asked_email=None,
           asked_by_id=None, context=None, expires_at=None) -> AgentPendingAsk:
    """Create a pending ask, suspend the run (if any), and dispatch the outbound notification.
    correlation_token = a random urlsafe token. If run_id given → set that AgentRun.status =
    'awaiting_human'. Post-commit, best-effort Slack DM (fail-open) via _dispatch_slack."""

def answer(db, ask, *, answer, answered_by_id) -> AgentPendingAsk:
    """THE choke point (inc. 2's Slack handler + the in-app endpoint both call this).
    Idempotent: no-op/409 if not 'pending'. Sets answer/answered_by/answered_at, status='answered';
    emits 'human_answered'; if ask.run_id → status back to 'running' and schedule resume(run, ask)."""

def open_for_user(db, user_id, *, workspace_id=None, newest_first=True) -> list[AgentPendingAsk]:
    """Open asks addressed to a user — the /me/asks inbox and inc. 2's free-text DM fallback."""

def expire_due(db, now) -> int:
    """Sweep 'pending' asks past expires_at → 'expired' (+ a nudge to the run). Cron/worker later."""

def _dispatch_slack(db, ask) -> None:
    """Outbound only (reuses notify_mention_slack's path): bot_token_for_workspace →
    lookup_user_by_email → post_message. Inc. 1 body links to the in-app answer surface
    ({FRONTEND}/asks/{id}); inc. 2 swaps this for a Block Kit 'Answer' button. Fail-open."""
```

Reuses: `slack_install.bot_token_for_workspace`, `slack_api.lookup_user_by_email` / `post_message`,
`event_bus.emit`, and the post-commit scheduling pattern from `mentions.sync_mentions_safe`.

### Resume contract (runtime-pluggable; `agent_task` is the reference)
`resume(run, ask)` re-enters the run's runtime with the answer injected. A runtime opts in by
implementing a resume entrypoint. **Increment 1 wires `agent_task`** (`services/agent_task_engine`):
on `ask_human` it persists `run.output_data['pending_ask_id']` and returns `awaiting_human`; `resume`
re-invokes the engine with the original `engine_input` plus a synthetic turn
`"Human answered '{question}': {answer}"`. Other runtimes (`spec_agent`, `langgraph`) adopt the same
`resume(run, ask)` signature in later increments. Standalone asks (`run_id=None`) skip resume.

## HTTP API — `app/api/agent_asks.py` (mount under `/repos/{owner}/{repo}/agent`)

| Method / path | Caller | Body / returns |
|---|---|---|
| `POST /repos/{o}/{r}/agent/asks` | **agent** (gpc_ key) | `{question, subject_type?, subject_id?, ask_username? \| ask_email?, run_id?, context?, expires_in_hours?}` → `{id, correlation_token, status:"awaiting_human"}` |
| `POST /repos/{o}/{r}/agent/asks/{id}/answer` | **human** | `{answer}` → the updated ask. 409 if not pending. |
| `GET /repos/{o}/{r}/agent/asks` | member | list (filter `status`, `subject_type`) |
| `GET /me/asks` | any user | open asks addressed to me across accessible repos (the answer inbox) |

**Auth / accountability.** Create requires an **agent identity** (gpc_ key) with tenant access
(reuse `ensure_repo_access` + the proposals access helpers). Answer requires the **asked user** or a
workspace **owner/admin**. Creating an ask is *execute* (allowed); it never advances readiness or
releases anything — consistent with the `AgentRole` contract. `ask_human` is added to the
`developer` / `program_manager` / spec roles' capability lists so it passes the ros gate.

## ros MCP tool — `apps/mcp/server.py` (thin proxy, matches existing style)

```python
@mcp.tool()
def ask_human(question: str, subject_type: str = "", subject_id: str = "",
              ask_username: str = "", ask_email: str = "", run_id: str = "",
              owner: str = "", repo: str = "") -> Any:
    """Ask a specific human a question and SUSPEND until they answer — use when you need a
    decision/answer only a person can give (owner sign-off, a missing requirement, a risky
    assumption). Returns immediately with {id, correlation_token, status:"awaiting_human"};
    the answer arrives asynchronously and resumes your run (you are re-invoked with it). Do NOT
    poll or block. Address it by ask_username (preferred) or ask_email. subject_type/subject_id
    tie it to a decision/issue/document so the captured answer attaches there."""
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/agent/asks", json={
        "question": question, "subject_type": subject_type or None,
        "subject_id": subject_id or None, "ask_username": ask_username or None,
        "ask_email": ask_email or None, "run_id": run_id or None,
    })
```

## Events
- `human_answered` — emitted on `answer()`; payload `{ask_id, run_id, subject_type, subject_id,
  answered_by, workspace_id}`. A subscriber calls `resume(run, ask)` (post-commit, off the request
  path, like the Slack-DM scheduling in mentions).
- (Reuse) no new emit needed on create; the outbound DM is the notification.

## Acceptance criteria / tests (`tests/test_agent_pending_asks.py`)
1. **Create suspends the run** — `POST …/asks` with `run_id` → row `status=pending`; the `AgentRun`
   flips to `awaiting_human`; `_dispatch_slack` invoked (mocked). Standalone (no `run_id`) also 201.
2. **Answer resumes** — `POST …/answer` → `status=answered`, `answer/answered_by/answered_at` set;
   `human_answered` emitted; run back to `running`; `resume` called with the answer (mocked runtime).
3. **Idempotent / guarded** — answering an already-`answered`/`expired`/`canceled` ask → 409, no
   second resume. Correlation token is unique.
4. **AuthZ** — non-asked non-manager answering → 403; agent creating without repo access → 403.
5. **Inbox** — `GET /me/asks` returns only the caller's open asks, across repos.
6. **Tenant isolation** — `kb.pending_asks` returns rows only for the GUC-scoped repo/workspace
   (mirror an existing kb-view isolation test).
7. **MCP** — `ask_human` proxies to the create endpoint and returns `{id, correlation_token,
   status:"awaiting_human"}` (extend `apps/mcp/test_server.py`).

## Deferred hooks (leave seams, don't build)
- `slack_channel_id` / `slack_message_ts` columns exist now but are populated in **inc. 2** (Block
  Kit + `message.im` ingestion). Inc. 2's handler calls `pending_asks.answer()` — the same choke point.
- When **Evidence** lands (decision-graph inc. 4), `answer()` also creates an `Evidence`
  (`collected_via='slack_reply'|'in_app'`) linked to `subject_*`; until then the answer on the ask is
  the record of truth passed to resume.
