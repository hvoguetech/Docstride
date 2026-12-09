"""Time in status: ``issue_status_periods``, one row per stay of an issue in a status.

Backfilled from the issue history (``status_changed`` events): an issue starts in the status its first change
moved it from, at the time it was opened; each change ends one stay and starts the next; the last stay runs
until now. Issues with no recorded change get one stay in their current status since they were opened. Older
events that stored a status's name instead of its key are mapped back to the key.

Revision ID: 0187
Revises: 0186
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0187"
down_revision = "0186"
branch_labels = None
depends_on = None

_DEFAULT_LABELS = {"to do": "open", "in progress": "in_progress", "waiting": "waiting", "blocked": "blocked",
                   "dev done": "dev_done", "closed": "closed", "open": "open"}


def upgrade() -> None:
    op.create_table(
        "issue_status_periods",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("issue_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("issues.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("entered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("left_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("source", sa.String(16), nullable=True),
        sa.Column("set_by_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"),
                  nullable=True),
    )
    op.create_index("ix_issue_status_periods_issue_entered", "issue_status_periods", ["issue_id", "entered_at"])
    _backfill(op.get_bind())


def _backfill(conn) -> None:
    import uuid
    labels: dict = {}
    for repo_id, key, label in conn.execute(sa.text("SELECT repository_id, key, label FROM repository_statuses")):
        labels.setdefault(repo_id, {})[label.strip().lower()] = key

    def key_of(repo_id, value):
        if not value:
            return None
        v = str(value).strip()
        low = v.lower()
        return labels.get(repo_id, {}).get(low) or _DEFAULT_LABELS.get(low) or v[:20]

    events: dict = {}
    for issue_id, created_at, payload in conn.execute(sa.text(
        "SELECT issue_id, created_at, payload FROM issue_events "
        "WHERE event_type = 'status_changed' AND issue_id IS NOT NULL AND undone_at IS NULL "
        "ORDER BY issue_id, created_at"
    )):
        events.setdefault(issue_id, []).append((created_at, payload or {}))

    rows = []
    for issue_id, repo_id, status, created_at, set_at, source, set_by in conn.execute(sa.text(
        "SELECT id, repository_id, status, created_at, status_set_at, status_source, status_set_by_id FROM issues"
    )):
        current = status or "open"
        start = created_at
        evs = events.get(issue_id, [])
        state = key_of(repo_id, evs[0][1].get("old_value")) if evs else None
        state = state or (current if not evs else "open")
        for at, p in evs:
            new = key_of(repo_id, p.get("new_value")) or state
            if at and start and at > start and new != state:
                rows.append({"id": uuid.uuid4(), "issue_id": issue_id, "status": state[:20], "entered_at": start,
                             "left_at": at, "source": None, "set_by_id": None})
                start = at
            state = new
        # A change the history missed (some paths wrote another kind of event): the issue knows when its
        # current status was set.
        if state != current and set_at and start and set_at > start:
            rows.append({"id": uuid.uuid4(), "issue_id": issue_id, "status": state[:20], "entered_at": start,
                         "left_at": set_at, "source": None, "set_by_id": None})
            start = set_at
        rows.append({"id": uuid.uuid4(), "issue_id": issue_id, "status": current[:20], "entered_at": start or set_at,
                     "left_at": None, "source": source, "set_by_id": set_by})
    rows = [r for r in rows if r["entered_at"] is not None]
    if rows:
        table = sa.table("issue_status_periods", *[sa.column(c) for c in
                         ("id", "issue_id", "status", "entered_at", "left_at", "source", "set_by_id")])
        for i in range(0, len(rows), 1000):
            conn.execute(table.insert(), rows[i:i + 1000])


def downgrade() -> None:
    op.drop_index("ix_issue_status_periods_issue_entered", table_name="issue_status_periods")
    op.drop_table("issue_status_periods")
