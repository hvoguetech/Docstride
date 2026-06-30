"""Spec attribute scoring (spec_quality_scores) + prompt registry (prompt_templates).

Revision ID: 0019
Revises: 0018
"""

from alembic import op
import sqlalchemy as sa


revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ── spec_quality_scores ── advisory per-revision LLM quality scores ──
    op.create_table(
        "spec_quality_scores",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("document_id", sa.UUID(), nullable=False),
        sa.Column("revision_id", sa.UUID(), nullable=False),
        sa.Column("repository_id", sa.UUID(), nullable=False),
        sa.Column("attribute", sa.String(length=40), nullable=False),
        sa.Column("score", sa.Integer(), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=True),
        sa.Column("evidence_span", sa.Text(), nullable=True),
        sa.Column("span_verified", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("model", sa.String(length=100), nullable=True),
        sa.Column("prompt_key", sa.String(length=80), nullable=True),
        sa.Column("prompt_version", sa.Integer(), nullable=True),
        sa.Column("prompt_scope", sa.String(length=20), nullable=True),
        sa.Column("scored_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"],
                                name=op.f("fk_spec_quality_scores_document_id_documents"),
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["revision_id"], ["document_revisions.id"],
                                name=op.f("fk_spec_quality_scores_revision_id_document_revisions"),
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["repository_id"], ["repositories.id"],
                                name=op.f("fk_spec_quality_scores_repository_id_repositories"),
                                ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_spec_quality_scores")),
        sa.UniqueConstraint("revision_id", "attribute", name="uq_spec_score_revision_attr"),
    )
    op.create_index(op.f("ix_spec_quality_scores_id"), "spec_quality_scores", ["id"])
    op.create_index(op.f("ix_spec_quality_scores_document_id"), "spec_quality_scores", ["document_id"])
    op.create_index(op.f("ix_spec_quality_scores_revision_id"), "spec_quality_scores", ["revision_id"])
    op.create_index(op.f("ix_spec_quality_scores_repository_id"), "spec_quality_scores", ["repository_id"])

    # ── prompt_templates ── scoped, versioned, project-overridable prompts ──
    op.create_table(
        "prompt_templates",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("key", sa.String(length=80), nullable=False),
        sa.Column("scope_type", sa.String(length=20), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=True),
        sa.Column("repository_id", sa.UUID(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("system_text", sa.Text(), nullable=False),
        sa.Column("user_preamble", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_by_id", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"],
                                name=op.f("fk_prompt_templates_workspace_id_workspaces"),
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["repository_id"], ["repositories.id"],
                                name=op.f("fk_prompt_templates_repository_id_repositories"),
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"],
                                name=op.f("fk_prompt_templates_created_by_id_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_prompt_templates")),
        sa.UniqueConstraint("key", "scope_type", "workspace_id", "repository_id", "version",
                            name="uq_prompt_key_scope_version"),
    )
    op.create_index(op.f("ix_prompt_templates_id"), "prompt_templates", ["id"])
    op.create_index(op.f("ix_prompt_templates_key"), "prompt_templates", ["key"])
    op.create_index(op.f("ix_prompt_templates_workspace_id"), "prompt_templates", ["workspace_id"])
    op.create_index(op.f("ix_prompt_templates_repository_id"), "prompt_templates", ["repository_id"])
    op.create_index(op.f("ix_prompt_templates_is_active"), "prompt_templates", ["is_active"])


def downgrade() -> None:
    op.drop_table("prompt_templates")
    op.drop_table("spec_quality_scores")
