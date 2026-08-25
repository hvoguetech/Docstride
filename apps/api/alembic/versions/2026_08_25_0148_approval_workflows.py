"""custom document-approval workflows (atlas #679)

Ordered stages gated by an LLM/HTTP call (a custom Command). A run walks a document through the
stages: gate PASS advances (final pass → real approval), gate FAIL posts a question to the stage's
responsible user and blocks.

Renumbered 0147→0148 (revises 0147) to sit after a concurrent 0147_document_scaffold_provenance.

Revision ID: 0148
Revises: 0147
Create Date: 2026-08-25
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


revision = "0148"
down_revision = "0147"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "approval_workflows",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("workspace_id", UUID(as_uuid=True),
                  sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("created_by_id", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"),
                  nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_table(
        "approval_stages",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("workflow_id", UUID(as_uuid=True),
                  sa.ForeignKey("approval_workflows.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("gate_command_id", UUID(as_uuid=True),
                  sa.ForeignKey("commands.id", ondelete="SET NULL"), nullable=True, index=True),
        sa.Column("responsible_user_id", UUID(as_uuid=True),
                  sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("workflow_id", "position", name="uq_approval_stage_workflow_position"),
    )
    op.create_table(
        "approval_runs",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("workflow_id", UUID(as_uuid=True),
                  sa.ForeignKey("approval_workflows.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("document_id", UUID(as_uuid=True),
                  sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("workspace_id", UUID(as_uuid=True),
                  sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("current_position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="running", index=True),
        sa.Column("started_by_id", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"),
                  nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_table(
        "approval_stage_results",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("run_id", UUID(as_uuid=True),
                  sa.ForeignKey("approval_runs.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("stage_id", UUID(as_uuid=True),
                  sa.ForeignKey("approval_stages.id", ondelete="SET NULL"), nullable=True, index=True),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("verdict", sa.String(length=10), nullable=True),
        sa.Column("response", sa.Text(), nullable=True),
        sa.Column("question_id", UUID(as_uuid=True),
                  sa.ForeignKey("spec_questions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("invocation_id", UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("approval_stage_results")
    op.drop_table("approval_runs")
    op.drop_table("approval_stages")
    op.drop_table("approval_workflows")
