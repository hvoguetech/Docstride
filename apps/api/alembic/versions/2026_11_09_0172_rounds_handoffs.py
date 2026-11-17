"""Rounds and hand-offs (docs/agent-loop-plan.md, step 2).

* issue_rounds — one iteration on an issue (1, 2, 3 …). A round stores the phases in effect when it
  opened, so a later change to a track never rewrites a round in progress. Opened by the first claim, a
  send-back, feedback, a failed check or a spec change; closed as handed_off / sent_back / accepted /
  superseded.
* handoffs — "over to you": from an actor to an agent role, a named agent or a person, for one phase of a
  round, about a commit / artifact / PR. The open hand-off (pending or claimed) is whose turn it is.
* round_id on comments, linked_pull_requests, linked_commits, work_inputs and issue_plan_steps — what
  happened in which round.

Backfill: every open issue already in flight (claimed, in progress, waiting, blocked or handed off) gets
round 1 with the phases in effect today and the right open hand-off — a claimed one for the first phase
when an agent holds the issue, a pending review by the accountable person when it is dev_done. Its
existing comments, links, inputs and plan steps are tagged with round 1. Untouched issues get nothing.

Additive.

Revision ID: 0172
Revises: 0171
"""

import json
import uuid

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID


revision = "0172"
down_revision = "0171"
branch_labels = None
depends_on = None

TAGGED = ("comments", "linked_pull_requests", "linked_commits", "work_inputs", "issue_plan_steps")
BUILTIN = [
    {"key": "implement", "label": "Implement", "owner": {"kind": "agent_role", "role": "developer"}},
    {"key": "review", "label": "Review", "owner": {"kind": "person"}},
]


def _has_table(t: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(t)


def _has_column(t: str, c: str) -> bool:
    return c in {col["name"] for col in sa.inspect(op.get_bind()).get_columns(t)}


def upgrade() -> None:
    if not _has_table("issue_rounds"):
        op.create_table(
            "issue_rounds",
            sa.Column("id", UUID(as_uuid=True), primary_key=True),
            sa.Column("issue_id", UUID(as_uuid=True), sa.ForeignKey("issues.id", ondelete="CASCADE"), nullable=False),
            sa.Column("number", sa.Integer(), nullable=False),
            sa.Column("phases", JSONB(), nullable=False),
            sa.Column("opened_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("opened_by_id", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("trigger", sa.String(20), nullable=False, server_default="initial"),
            sa.Column("goal", sa.Text(), nullable=True),
            sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("closed_by_id", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("outcome", sa.String(20), nullable=True),
            sa.UniqueConstraint("issue_id", "number", name="uq_issue_rounds_issue_number"),
        )
        op.create_index("ix_issue_rounds_issue_id", "issue_rounds", ["issue_id"])

    if not _has_table("handoffs"):
        op.create_table(
            "handoffs",
            sa.Column("id", UUID(as_uuid=True), primary_key=True),
            sa.Column("round_id", UUID(as_uuid=True), sa.ForeignKey("issue_rounds.id", ondelete="CASCADE"), nullable=False),
            sa.Column("issue_id", UUID(as_uuid=True), sa.ForeignKey("issues.id", ondelete="CASCADE"), nullable=False),
            sa.Column("phase_key", sa.String(40), nullable=False),
            sa.Column("from_actor_id", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("to_kind", sa.String(16), nullable=False),
            sa.Column("to_role", sa.String(40), nullable=True),
            sa.Column("to_user_id", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("about", JSONB(), nullable=True),
            sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
            sa.Column("claimed_by_id", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("done_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("result", JSONB(), nullable=True),
            sa.Column("note", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        )
        op.create_index("ix_handoffs_round_id", "handoffs", ["round_id"])
        op.create_index("ix_handoffs_issue_status", "handoffs", ["issue_id", "status"])

    for t in TAGGED:
        if not _has_column(t, "round_id"):
            op.add_column(t, sa.Column("round_id", UUID(as_uuid=True),
                                       sa.ForeignKey("issue_rounds.id", ondelete="SET NULL"), nullable=True))
            op.create_index(f"ix_{t}_round_id", t, ["round_id"])

    _backfill()


def _phases_of_track(bind, track_id) -> list:
    if not track_id:
        return []
    rows = bind.execute(sa.text(
        "SELECT key, label, owner, produces, requires, auto FROM phase_templates "
        "WHERE track_id = :t ORDER BY position"), {"t": track_id}).fetchall()
    out = []
    for r in rows:
        p = {"key": r.key, "label": r.label, "owner": r.owner}
        for k in ("produces", "requires", "auto"):
            if getattr(r, k):
                p[k] = getattr(r, k)
        out.append(p)
    return out


def _user_id(bind, username):
    if not username:
        return None
    row = bind.execute(sa.text("SELECT id FROM users WHERE username = :u"), {"u": username}).first()
    return row[0] if row else None


def _backfill() -> None:
    bind = op.get_bind()
    if bind.execute(sa.text("SELECT 1 FROM issue_rounds LIMIT 1")).first():
        return
    issues = bind.execute(sa.text(
        "SELECT i.id, i.status, i.is_locked, i.locked_by_id, i.locked_at, i.updated_at, i.phases, i.track_id, "
        "r.default_track_id, r.workspace_id "
        "FROM issues i JOIN repositories r ON r.id = i.repository_id "
        "WHERE i.state::text IN ('OPEN', 'open') "
        "AND (i.is_locked IS TRUE OR i.status IN ('in_progress', 'waiting', 'blocked', 'dev_done'))")).fetchall()
    ws_default: dict = {}
    for row in issues:
        if row.workspace_id not in ws_default:
            t = bind.execute(sa.text("SELECT id FROM tracks WHERE workspace_id = :w AND is_default ORDER BY sort LIMIT 1"),
                             {"w": row.workspace_id}).first() if row.workspace_id else None
            ws_default[row.workspace_id] = t[0] if t else None
        phases = row.phases or []
        if not phases:
            for tid in (row.track_id, row.default_track_id, ws_default[row.workspace_id]):
                phases = _phases_of_track(bind, tid)
                if phases:
                    break
        phases = phases or BUILTIN
        round_id = uuid.uuid4()
        bind.execute(sa.text(
            "INSERT INTO issue_rounds (id, issue_id, number, phases, opened_at, opened_by_id, trigger) "
            "VALUES (:id, :issue, 1, CAST(:phases AS JSONB), COALESCE(:at, now()), :by, 'initial')"),
            {"id": round_id, "issue": row.id, "phases": json.dumps(phases),
             "at": row.locked_at or row.updated_at, "by": row.locked_by_id})
        if row.status == "dev_done":
            people = [p for p in phases if (p.get("owner") or {}).get("kind") == "person"]
            phase = people[-1] if people else phases[-1]
            owner = phase.get("owner") or {}
            to_user = _user_id(bind, owner.get("username"))
            values = {"phase": phase["key"], "kind": "person", "role": None, "user": to_user, "status": "pending",
                      "claimed_by": None, "claimed_at": None, "at": row.updated_at}
        else:
            phase = phases[0]
            owner = phase.get("owner") or {}
            kind = owner.get("kind") or "agent_role"
            to_user = _user_id(bind, owner.get("username"))
            held = bool(row.is_locked and row.locked_by_id)
            values = {"phase": phase["key"], "kind": kind, "role": owner.get("role"), "user": to_user,
                      "status": "claimed" if held else "pending",
                      "claimed_by": row.locked_by_id if held else None, "claimed_at": row.locked_at if held else None,
                      "at": row.locked_at or row.updated_at}
        bind.execute(sa.text(
            "INSERT INTO handoffs (id, round_id, issue_id, phase_key, to_kind, to_role, to_user_id, status, "
            "claimed_by_id, claimed_at, created_at) "
            "VALUES (:id, :round, :issue, :phase, :kind, :role, :user, :status, :claimed_by, :claimed_at, COALESCE(:at, now()))"),
            {"id": uuid.uuid4(), "round": round_id, "issue": row.id, **values})
        for t in TAGGED:
            bind.execute(sa.text(f"UPDATE {t} SET round_id = :r WHERE issue_id = :i AND round_id IS NULL"),
                         {"r": round_id, "i": row.id})


def downgrade() -> None:
    for t in TAGGED:
        if _has_column(t, "round_id"):
            op.drop_index(f"ix_{t}_round_id", table_name=t)
            op.drop_column(t, "round_id")
    if _has_table("handoffs"):
        op.drop_index("ix_handoffs_issue_status", table_name="handoffs")
        op.drop_index("ix_handoffs_round_id", table_name="handoffs")
        op.drop_table("handoffs")
    if _has_table("issue_rounds"):
        op.drop_index("ix_issue_rounds_issue_id", table_name="issue_rounds")
        op.drop_table("issue_rounds")
