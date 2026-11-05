"""Track hierarchy (docs/agent-loop-plan.md §2.3, phase 2).

A track may extend one parent (``tracks.parent_track_id``, there since 0171). The child keeps only what
differs: its ``phase_templates`` rows are phases it changed (same key as the parent's) or added, and
``tracks.removed_phase_keys`` lists the parent's phases it dropped. ``phase_templates.after_key`` says where
a child's phase sits — after which phase of the flattened list (NULL = first) — so a phase the parent adds
later slots in around it; ``position`` is the fallback when that phase is gone.

Additive.

Revision ID: 0176
Revises: 0175
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB


revision = "0176"
down_revision = "0175"
branch_labels = None
depends_on = None


def _has_column(t: str, c: str) -> bool:
    return c in {col["name"] for col in sa.inspect(op.get_bind()).get_columns(t)}


def upgrade() -> None:
    if not _has_column("tracks", "removed_phase_keys"):
        op.add_column("tracks", sa.Column("removed_phase_keys", JSONB(), nullable=True))
    if not _has_column("phase_templates", "after_key"):
        op.add_column("phase_templates", sa.Column("after_key", sa.String(40), nullable=True))


def downgrade() -> None:
    if _has_column("phase_templates", "after_key"):
        op.drop_column("phase_templates", "after_key")
    if _has_column("tracks", "removed_phase_keys"):
        op.drop_column("tracks", "removed_phase_keys")
