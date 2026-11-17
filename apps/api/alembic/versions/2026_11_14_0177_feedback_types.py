"""Feedback types (docs/agent-loop-plan.md, step 5 follow-up).

* feedback_types — a workspace's kinds of feedback: key (what ``feedback_items.severity`` stores, so every
  existing "blocker" / "should" / "nit" row stays valid and nothing is rewritten), label, colour, position,
  built-in / hidden, and four yes/no behaviours: sends back, blocks closing, only a person can drop it,
  counts in Agents live.
* The three built-in types are added for every existing workspace, with the behaviours Blocker, Should and
  Nit have always had (a blocker blocks closing, can't be dropped by an agent and counts in Agents live) plus
  the new one: a person's blocker sends the work back. A workspace created later gets them the first time
  its types are changed; until then they are read from code (services/feedback_types.py).

Additive.

Revision ID: 0177
Revises: 0176
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


revision = "0177"
down_revision = "0176"
branch_labels = None
depends_on = None


def _has_table(t: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(t)


def upgrade() -> None:
    if not _has_table("feedback_types"):
        op.create_table(
            "feedback_types",
            sa.Column("id", UUID(as_uuid=True), primary_key=True),
            sa.Column("workspace_id", UUID(as_uuid=True), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
            sa.Column("key", sa.String(16), nullable=False),
            sa.Column("label", sa.String(40), nullable=False),
            sa.Column("color", sa.String(12), nullable=False, server_default="grey"),
            sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("is_builtin", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("hidden", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("sends_back", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("blocks_closing", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("person_only_drop", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("counts_in_live", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.UniqueConstraint("workspace_id", "key", name="uq_feedback_types_workspace_key"),
        )
        op.create_index("ix_feedback_types_workspace_id", "feedback_types", ["workspace_id"])
        op.execute("""
            INSERT INTO feedback_types (id, workspace_id, key, label, color, position, is_builtin, hidden,
                                        sends_back, blocks_closing, person_only_drop, counts_in_live)
            SELECT gen_random_uuid(), w.id, v.key, v.label, v.color, v.position, true, false,
                   v.sends_back, v.blocks_closing, v.person_only_drop, v.counts_in_live
              FROM workspaces w
             CROSS JOIN (VALUES
                ('blocker', 'Blocker', 'red',   0, true,  true,  true,  true),
                ('should',  'Should',  'amber', 1, false, false, false, false),
                ('nit',     'Nit',     'grey',  2, false, false, false, false)
             ) AS v(key, label, color, position, sends_back, blocks_closing, person_only_drop, counts_in_live)
            ON CONFLICT (workspace_id, key) DO NOTHING
        """)


def downgrade() -> None:
    if _has_table("feedback_types"):
        op.drop_index("ix_feedback_types_workspace_id", table_name="feedback_types")
        op.drop_table("feedback_types")
