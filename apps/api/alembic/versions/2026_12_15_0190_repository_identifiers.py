"""Project identifiers: ``repositories.identifier`` (the DP in DP-9) and ``repository_identifier_aliases``.

Every existing project gets an identifier from its name (initials, or the first three letters of a single word),
made unique by adding a letter or a digit (0191 then makes that unique across all projects).

Revision ID: 0190
Revises: 0189
"""

import re
import uuid as _uuid

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0190"
down_revision = "0189"
branch_labels = None
depends_on = None


def _words(name):
    spaced = re.sub(r"([a-z])([A-Z])", r"\1 \2", name or "")
    return [w for w in (re.sub(r"[^A-Za-z0-9]", "", x) for x in re.split(r"[\s._\-]+", spaced)) if w]


def _base(name):
    w = _words(name)
    b = ("".join(x[0] for x in w)[:6] if len(w) >= 2 else (w[0][:3] if w else "PRJ")).upper()
    b = re.sub(r"^[^A-Z]+", "", b) or "P"
    if len(b) < 2:
        letters = re.sub(r"[^A-Z0-9]", "", (w[0] if w else "PR").upper())
        b = letters[:2] if len(letters) >= 2 else (b + "X")[:2]
    return b[:6]


def _candidates(name):
    b = _base(name)
    yield b
    for ch in re.sub(r"[^A-Z]", "", (name or "").upper()):
        if len(b) < 6:
            yield (b + ch)[:6]
    for d in range(2, 1000):
        yield b[: 6 - len(str(d))] + str(d)


def upgrade() -> None:
    op.add_column("repositories", sa.Column("identifier", sa.String(6), nullable=True))
    op.create_index("ix_repositories_identifier", "repositories", ["identifier"])
    op.create_table(
        "repository_identifier_aliases",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("repository_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False),
        sa.Column("identifier", sa.String(6), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("repository_id", "identifier", name="uq_repo_identifier_alias"),
    )
    op.create_index("ix_repository_identifier_aliases_repository_id", "repository_identifier_aliases", ["repository_id"])
    op.create_index("ix_repository_identifier_aliases_identifier", "repository_identifier_aliases", ["identifier"])

    # Backfill: oldest project first gets the plain suggestion.
    conn = op.get_bind()
    rows = conn.execute(sa.text(
        "SELECT id, name, workspace_id, owner_id FROM repositories ORDER BY created_at, id")).fetchall()
    used: dict = {}
    for rid, name, ws, owner in rows:
        scope = ("ws", str(ws)) if ws is not None else ("own", str(owner))
        seen = used.setdefault(scope, set())
        for c in _candidates(name):
            if re.match(r"^[A-Z][A-Z0-9]{1,5}$", c) and c not in seen:
                seen.add(c)
                conn.execute(sa.text("UPDATE repositories SET identifier = :c WHERE id = :id"), {"c": c, "id": rid})
                break

    # Unique within a workspace; for personal projects, unique per owner.
    op.create_index("uq_repositories_ws_identifier", "repositories", ["workspace_id", "identifier"], unique=True,
                    postgresql_where=sa.text("workspace_id IS NOT NULL AND identifier IS NOT NULL"))
    op.create_index("uq_repositories_owner_identifier", "repositories", ["owner_id", "identifier"], unique=True,
                    postgresql_where=sa.text("workspace_id IS NULL AND identifier IS NOT NULL"))


def downgrade() -> None:
    op.drop_index("uq_repositories_owner_identifier", table_name="repositories")
    op.drop_index("uq_repositories_ws_identifier", table_name="repositories")
    op.drop_index("ix_repository_identifier_aliases_identifier", table_name="repository_identifier_aliases")
    op.drop_index("ix_repository_identifier_aliases_repository_id", table_name="repository_identifier_aliases")
    op.drop_table("repository_identifier_aliases")
    op.drop_index("ix_repositories_identifier", table_name="repositories")
    op.drop_column("repositories", "identifier")
