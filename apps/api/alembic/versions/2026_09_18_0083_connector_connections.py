"""Connector connections — our workspace→CE-connection mapping (atlas #505).

Additive: the tenant-boundary table for connections created against the shared Activepieces CE
project. Stores the mapping only (no secrets).

Revision ID: 0083
Revises: 0082
"""

from alembic import op
import sqlalchemy as sa


revision = "0083"
down_revision = "0082"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "connector_connections",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.Column("connector_key", sa.String(length=120), nullable=False),
        sa.Column("piece_name", sa.String(length=200), nullable=False),
        sa.Column("display_name", sa.String(length=200), nullable=False),
        sa.Column("ce_connection_id", sa.String(length=120), nullable=False),
        sa.Column("ce_external_id", sa.String(length=200), nullable=False),
        sa.Column("created_by_id", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], name=op.f("fk_connector_connections_workspace_id_workspaces"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"], name=op.f("fk_connector_connections_created_by_id_users"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_connector_connections")),
        sa.UniqueConstraint("workspace_id", "ce_external_id", name="uq_connector_conn_ws_external"),
    )
    op.create_index(op.f("ix_connector_connections_id"), "connector_connections", ["id"])
    op.create_index(op.f("ix_connector_connections_workspace_id"), "connector_connections", ["workspace_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_connector_connections_workspace_id"), table_name="connector_connections")
    op.drop_index(op.f("ix_connector_connections_id"), table_name="connector_connections")
    op.drop_table("connector_connections")
