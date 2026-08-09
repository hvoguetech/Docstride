"""Decision collaboration: owner + stakeholder approvals + kb views (decision-graph plan).

Extends the existing forward-only ``decisions`` capture table toward a first-class, collaborative,
URL-addressable object (see docs/decision-graph-plan.md, Increment 1):
  * ``decisions.owner_id`` — the accountable owner (distinct from ``decided_by`` = who chose).
  * ``decision_approvals`` — one verdict per (decision, user): approved / changes_requested / pending.
  * ``kb.decisions`` + ``kb.decision_approvals`` — tenant-scoped read views so the Product Agent /
    query_project_data can reason over open decisions, ownerless decisions, pending approvals, etc.

Idempotent + additive, matching the 0099 decisions convention (guards for fresh/CI create_all DBs).

Revision ID: 0103
Revises: 0102

(Renumbered 0102→0103 to resolve a duplicate-0102 collision with
0102_backfill_doc_workspace_id, which was merged + deployed to prod first. This migration is
idempotent and had not been deployed, so it simply chains after the backfill.)
"""

from alembic import op
import sqlalchemy as sa


revision = "0103"
down_revision = "0102"
branch_labels = None
depends_on = None


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def _has_column(table: str, col: str) -> bool:
    insp = sa.inspect(op.get_bind())
    return _has_table(table) and any(c["name"] == col for c in insp.get_columns(table))


def upgrade() -> None:
    # 1) owner_id on decisions
    if _has_table("decisions") and not _has_column("decisions", "owner_id"):
        op.add_column("decisions", sa.Column("owner_id", sa.UUID(), nullable=True))
        op.create_foreign_key(op.f("fk_decisions_owner_id_users"), "decisions", "users",
                              ["owner_id"], ["id"], ondelete="SET NULL")
        op.create_index(op.f("ix_decisions_owner_id"), "decisions", ["owner_id"])

    # 2) decision_approvals
    if not _has_table("decision_approvals"):
        op.create_table(
            "decision_approvals",
            sa.Column("id", sa.UUID(), nullable=False),
            sa.Column("decision_id", sa.UUID(), nullable=False),
            sa.Column("user_id", sa.UUID(), nullable=False),
            sa.Column("status", sa.String(length=24), nullable=False),
            sa.Column("comment", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
            sa.ForeignKeyConstraint(["decision_id"], ["decisions.id"],
                                    name=op.f("fk_decision_approvals_decision_id_decisions"), ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"],
                                    name=op.f("fk_decision_approvals_user_id_users"), ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id", name=op.f("pk_decision_approvals")),
            sa.UniqueConstraint("decision_id", "user_id", name="uq_decision_approval_user"),
        )
        op.create_index(op.f("ix_decision_approvals_decision_id"), "decision_approvals", ["decision_id"])
        op.create_index(op.f("ix_decision_approvals_user_id"), "decision_approvals", ["user_id"])

    # 3) kb.* views (tenant-scoped; kb schema + kb_readonly role come from 0101). Best-effort grant.
    op.execute("CREATE SCHEMA IF NOT EXISTS kb;")
    op.execute(
        "CREATE OR REPLACE VIEW kb.decisions WITH (security_barrier=true) AS "
        "SELECT d.id, d.header, d.prompt, d.status, d.source, d.multi_select, d.rationale, "
        "       d.owner_id, ow.username AS owner_username, "
        "       d.decided_by, db.username AS decided_by_username, d.decided_at, "
        "       d.repository_id, d.workspace_id, d.run_id, d.created_at, d.updated_at "
        "FROM decisions d "
        "LEFT JOIN users ow ON ow.id = d.owner_id "
        "LEFT JOIN users db ON db.id = d.decided_by "
        "WHERE d.repository_id = NULLIF(current_setting('app.repo_id', true), '')::uuid "
        "   OR d.workspace_id = NULLIF(current_setting('app.workspace_id', true), '')::uuid;"
    )
    op.execute(
        "CREATE OR REPLACE VIEW kb.decision_approvals WITH (security_barrier=true) AS "
        "SELECT a.id, a.decision_id, d.header AS decision_header, d.repository_id, d.workspace_id, "
        "       a.user_id, u.username AS user_username, a.status, a.comment, a.created_at "
        "FROM decision_approvals a "
        "JOIN decisions d ON d.id = a.decision_id "
        "LEFT JOIN users u ON u.id = a.user_id "
        "WHERE d.repository_id = NULLIF(current_setting('app.repo_id', true), '')::uuid "
        "   OR d.workspace_id = NULLIF(current_setting('app.workspace_id', true), '')::uuid;"
    )
    op.execute(
        "DO $$ BEGIN "
        "GRANT SELECT ON kb.decisions, kb.decision_approvals TO kb_readonly; "
        "EXCEPTION WHEN undefined_object OR insufficient_privilege THEN "
        "RAISE NOTICE 'kb_readonly grant skipped: %', SQLERRM; END $$;"
    )


def downgrade() -> None:
    op.execute("DROP VIEW IF EXISTS kb.decision_approvals;")
    op.execute("DROP VIEW IF EXISTS kb.decisions;")
    if _has_table("decision_approvals"):
        op.drop_table("decision_approvals")
    if _has_column("decisions", "owner_id"):
        op.drop_index(op.f("ix_decisions_owner_id"), table_name="decisions")
        op.drop_constraint(op.f("fk_decisions_owner_id_users"), "decisions", type_="foreignkey")
        op.drop_column("decisions", "owner_id")
