"""teams + team_members — workspace member groups (atlas #404).

Named sets of workspace members granted access as a unit (the FGA `group` grantee).
Additive, idempotent. Distinct from issue `groups`.

Revision ID: 0066
Revises: 0065
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0066"
down_revision = "0065"
branch_labels = None
depends_on = None


def _has_table(name: str) -> bool:
    return name in sa.inspect(op.get_bind()).get_table_names()


def upgrade() -> None:
    if not _has_table("teams"):
        op.create_table(
            "teams",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column(
                "workspace_id", postgresql.UUID(as_uuid=True),
                sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False,
            ),
            sa.Column("name", sa.String(100), nullable=False),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column(
                "created_by", postgresql.UUID(as_uuid=True),
                sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True,
            ),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.UniqueConstraint("workspace_id", "name", name="uq_team_workspace_name"),
        )
        op.create_index("ix_teams_workspace_id", "teams", ["workspace_id"])

    if not _has_table("team_members"):
        op.create_table(
            "team_members",
            sa.Column(
                "team_id", postgresql.UUID(as_uuid=True),
                sa.ForeignKey("teams.id", ondelete="CASCADE"), primary_key=True,
            ),
            sa.Column(
                "user_id", postgresql.UUID(as_uuid=True),
                sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True,
            ),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        )
        op.create_index("ix_team_members_user_id", "team_members", ["user_id"])


def downgrade() -> None:
    if _has_table("team_members"):
        op.drop_table("team_members")
    if _has_table("teams"):
        op.drop_table("teams")
