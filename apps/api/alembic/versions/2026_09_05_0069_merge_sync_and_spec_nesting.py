"""Merge the two 0066 branches: external-tracker sync (0067) + spec-section nesting (0068).

Both 0067 and 0068 branch from 0066 (they were built in parallel sessions — the sync
foundation, atlas #413, and nested spec sections, atlas #410). This is a no-op MERGE
revision that joins the two heads back into a single line so `alembic upgrade head` is
unambiguous. It adds/alters nothing itself; each parent already carries its own DDL.

Revision ID: 0069
Revises: 0067, 0068
"""

# revision identifiers, used by Alembic.
revision = "0069"
down_revision = ("0067", "0068")
branch_labels = None
depends_on = None


def upgrade() -> None:
    """No-op: this revision only reunites the 0067/0068 branches."""


def downgrade() -> None:
    """No-op: splits back into the 0067 and 0068 heads."""
