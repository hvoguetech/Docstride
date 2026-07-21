"""Per-(workspace × stage) AI config + owner override + superadmin flag (atlas #357).

Foundation for centralized per-stage AI configuration (epic #356): two tiers
(admin ``ai_stage_config`` + owner ``ai_stage_override``, each unique per (workspace, stage))
and a platform ``users.is_superadmin`` flag. Additive + idempotent (no-op where objects
already exist), safe on the adopted prod DB.

Revision ID: 0056
Revises: 0055
"""

from alembic import op
import sqlalchemy as sa


revision = "0056"
down_revision = "0055"
branch_labels = None
depends_on = None


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def _has_column(table: str, column: str) -> bool:
    insp = sa.inspect(op.get_bind())
    if not insp.has_table(table):
        return False
    return any(c["name"] == column for c in insp.get_columns(table))


def _stage_table(name: str, *, with_disabled: bool, with_created_by: bool) -> None:
    cols = [
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.Column("stage", sa.String(length=64), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=True),
        sa.Column("model", sa.String(length=100), nullable=True),
        sa.Column("api_key_enc", sa.Text(), nullable=True),
    ]
    if with_disabled:
        cols.append(sa.Column("disabled", sa.Boolean(), server_default=sa.false(), nullable=False))
    if with_created_by:
        cols.append(sa.Column("created_by_id", sa.UUID(), nullable=True))
    cols += [
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    ]
    fks = [sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"],
                                   name=op.f(f"fk_{name}_workspace_id_workspaces"), ondelete="CASCADE")]
    if with_created_by:
        fks.append(sa.ForeignKeyConstraint(["created_by_id"], ["users.id"],
                                           name=op.f(f"fk_{name}_created_by_id_users"), ondelete="SET NULL"))
    op.create_table(
        name, *cols, *fks,
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{name}")),
        sa.UniqueConstraint("workspace_id", "stage", name=f"uq_{name}_ws_stage"),
    )
    op.create_index(op.f(f"ix_{name}_id"), name, ["id"])
    op.create_index(op.f(f"ix_{name}_workspace_id"), name, ["workspace_id"])


def upgrade() -> None:
    if not _has_column("users", "is_superadmin"):
        op.add_column("users", sa.Column("is_superadmin", sa.Boolean(),
                                          server_default=sa.false(), nullable=False))
    if not _has_table("ai_stage_config"):
        _stage_table("ai_stage_config", with_disabled=True, with_created_by=True)
    if not _has_table("ai_stage_override"):
        _stage_table("ai_stage_override", with_disabled=False, with_created_by=False)


def downgrade() -> None:
    if _has_table("ai_stage_override"):
        op.drop_table("ai_stage_override")
    if _has_table("ai_stage_config"):
        op.drop_table("ai_stage_config")
    if _has_column("users", "is_superadmin"):
        op.drop_column("users", "is_superadmin")
