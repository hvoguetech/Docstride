"""Make project identifiers unique across all projects, not just per workspace / per owner's personal projects.

0190 allowed the same identifier once in a workspace and once among an owner's personal projects, so both could
show up side by side (alpha-repo AR and demo-project AR). This fixes any such clashes and swaps the two partial
unique indexes for one global unique index.

Clashes: the project that has held the identifier longest keeps it (one that never changed its identifier wins over
one that was renamed onto it, then the oldest project). Every other project goes back to its most recent old
identifier if that's free, otherwise gets a fresh one from its name.

Revision ID: 0191
Revises: 0190
"""

import re

from alembic import op
import sqlalchemy as sa


revision = "0191"
down_revision = "0190"
branch_labels = None
depends_on = None

IDENT = re.compile(r"^[A-Z][A-Z0-9]{1,5}$")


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
    conn = op.get_bind()
    rows = conn.execute(sa.text("""
        SELECT r.id, r.name, r.identifier,
               (SELECT count(*) FROM repository_identifier_aliases a WHERE a.repository_id = r.id) AS renamed
        FROM repositories r
        WHERE r.identifier IS NOT NULL
        ORDER BY r.identifier, renamed, r.created_at, r.id
    """)).fetchall()
    aliases = conn.execute(sa.text(
        "SELECT repository_id, identifier FROM repository_identifier_aliases ORDER BY created_at DESC")).fetchall()
    alias_owner = {}
    latest_alias = {}
    for repo_id, ident in aliases:
        alias_owner.setdefault(ident, repo_id)
        latest_alias.setdefault(repo_id, []).append(ident)

    used = set()
    losers = []
    for repo_id, name, ident, _ in rows:
        if ident in used:
            losers.append((repo_id, name, ident))
        else:
            used.add(ident)
    for repo_id, name, ident in losers:
        options = list(latest_alias.get(repo_id, [])) + list(_candidates(name))
        for c in options:
            if IDENT.match(c) and c not in used and alias_owner.get(c, repo_id) == repo_id:
                used.add(c)
                conn.execute(sa.text("UPDATE repositories SET identifier = :c WHERE id = :id"), {"c": c, "id": repo_id})
                # The clashing key now belongs to the other project, so don't keep it as this one's alias.
                conn.execute(sa.text(
                    "DELETE FROM repository_identifier_aliases WHERE repository_id = :id AND identifier = :c"),
                    {"id": repo_id, "c": c})
                break

    op.drop_index("uq_repositories_owner_identifier", table_name="repositories")
    op.drop_index("uq_repositories_ws_identifier", table_name="repositories")
    op.create_index("uq_repositories_identifier", "repositories", ["identifier"], unique=True,
                    postgresql_where=sa.text("identifier IS NOT NULL"))


def downgrade() -> None:
    op.drop_index("uq_repositories_identifier", table_name="repositories")
    op.create_index("uq_repositories_ws_identifier", "repositories", ["workspace_id", "identifier"], unique=True,
                    postgresql_where=sa.text("workspace_id IS NOT NULL AND identifier IS NOT NULL"))
    op.create_index("uq_repositories_owner_identifier", "repositories", ["owner_id", "identifier"], unique=True,
                    postgresql_where=sa.text("workspace_id IS NULL AND identifier IS NOT NULL"))
