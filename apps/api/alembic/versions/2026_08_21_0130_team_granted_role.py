"""teams.granted_role — a team can confer a workspace role on its members (atlas: teams as an access
unit). Nullable: null = the team is just a group (for sharing / @-grants); set = members are treated
as holding that role for project access. Additive + idempotent.

Revision ID: 0130
Revises: 0129
"""

from alembic import op
import sqlalchemy as sa


revision = "0130"
down_revision = "0129"
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if insp.has_table("teams"):
        cols = {c["name"] for c in insp.get_columns("teams")}
        if "granted_role" not in cols:
            op.add_column("teams", sa.Column("granted_role", sa.String(32), nullable=True))


def downgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if insp.has_table("teams"):
        cols = {c["name"] for c in insp.get_columns("teams")}
        if "granted_role" in cols:
            op.drop_column("teams", "granted_role")
