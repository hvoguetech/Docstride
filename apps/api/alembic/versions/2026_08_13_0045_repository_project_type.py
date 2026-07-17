"""Repository project_type — the project's language/framework stack.

Drives code-gen scaffolding: the orchestrator seeds a new project's working tree from the
prebuilt template for this stack (python | nextjs | java-spring-boot) before the coding agent
runs. Nullable + additive — existing projects keep NULL (no scaffold).

Revision ID: 0045
Revises: 0044
"""

from alembic import op
import sqlalchemy as sa


revision = "0045"
down_revision = "0044"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("repositories", sa.Column("project_type", sa.String(length=40), nullable=True))


def downgrade() -> None:
    op.drop_column("repositories", "project_type")
