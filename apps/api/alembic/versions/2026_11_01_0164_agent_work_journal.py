"""Agent work journal: issue plans, journal comment kinds, idempotent agent issues, progress sinks.

* issue_plan_steps (new) + issues.plan_version / plan_updated_at / plan_updated_by_id
* issues.creation_key (+ unique per repository when set) — idempotent agent-created subtasks
* comments.kind / meta / addressed_at / addressed_by_id — progress, questions, answers, feedback
* progress_sinks (new) — where a workspace forwards journal events (MCP / webhook)
* existing working-memory plans (run_plans, atlas #259) are copied into issue_plan_steps — the
  journal plan supersedes them (status todo → pending); run_plans is left in place, unused

Additive; existing rows are unaffected (comments default to kind='comment').

Revision ID: 0164
Revises: 0163
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID


revision = "0164"
down_revision = "0163"
branch_labels = None
depends_on = None


# Copy the atlas #259 working-memory plans into the journal plan (tested in
# tests/test_agent_work_journal.py). Issues that already have journal steps are left alone.
COPY_RUN_PLANS_SQL = """
    INSERT INTO issue_plan_steps (id, issue_id, position, title, status, updated_by_id)
    SELECT gen_random_uuid(), rp.issue_id, (e.ord - 1)::int, left(e.step->>'text', 300),
           CASE e.step->>'status' WHEN 'doing' THEN 'doing' WHEN 'done' THEN 'done' ELSE 'pending' END,
           rp.updated_by_id
    FROM run_plans rp, jsonb_array_elements(rp.steps) WITH ORDINALITY AS e(step, ord)
    WHERE coalesce(e.step->>'text', '') <> ''
      AND NOT EXISTS (SELECT 1 FROM issue_plan_steps s WHERE s.issue_id = rp.issue_id)
"""
MARK_COPIED_PLANS_SQL = """
    UPDATE issues i SET plan_version = 1, plan_updated_at = rp.updated_at, plan_updated_by_id = rp.updated_by_id
    FROM run_plans rp
    WHERE rp.issue_id = i.id AND i.plan_version = 0
      AND EXISTS (SELECT 1 FROM issue_plan_steps s WHERE s.issue_id = i.id)
"""


def _has_table(t: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(t)


def _has_column(t: str, c: str) -> bool:
    return any(col["name"] == c for col in sa.inspect(op.get_bind()).get_columns(t))


def upgrade() -> None:
    if not _has_table("issue_plan_steps"):
        op.create_table(
            "issue_plan_steps",
            sa.Column("id", UUID(as_uuid=True), primary_key=True),
            sa.Column("issue_id", UUID(as_uuid=True), sa.ForeignKey("issues.id", ondelete="CASCADE"), nullable=False),
            sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("title", sa.String(300), nullable=False),
            sa.Column("detail", sa.Text(), nullable=True),
            sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
            sa.Column("updated_by_id", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        )
        op.create_index("ix_issue_plan_steps_issue_id", "issue_plan_steps", ["issue_id"])

    for col in (
        sa.Column("plan_version", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("plan_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("plan_updated_by_id", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("creation_key", sa.String(80), nullable=True),
    ):
        if not _has_column("issues", col.name):
            op.add_column("issues", col)
    op.execute("CREATE UNIQUE INDEX IF NOT EXISTS uq_issues_repo_creation_key "
               "ON issues (repository_id, creation_key) WHERE creation_key IS NOT NULL")

    for col in (
        sa.Column("kind", sa.String(16), nullable=False, server_default="comment"),
        sa.Column("meta", JSONB(), nullable=True),
        sa.Column("addressed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("addressed_by_id", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
    ):
        if not _has_column("comments", col.name):
            op.add_column("comments", col)

    if _has_table("run_plans"):
        op.execute(COPY_RUN_PLANS_SQL)
        op.execute(MARK_COPIED_PLANS_SQL)

    if not _has_table("progress_sinks"):
        op.create_table(
            "progress_sinks",
            sa.Column("id", UUID(as_uuid=True), primary_key=True),
            sa.Column("workspace_id", UUID(as_uuid=True), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
            sa.Column("name", sa.String(120), nullable=False),
            sa.Column("kind", sa.String(16), nullable=False, server_default="mcp"),
            sa.Column("enabled", sa.Boolean(), nullable=False, server_default="true"),
            sa.Column("endpoint_url", sa.Text(), nullable=False),
            sa.Column("auth_encrypted", sa.Text(), nullable=True),
            sa.Column("events", JSONB(), nullable=False, server_default="[]"),
            sa.Column("tool_name", sa.String(120), nullable=True),
            sa.Column("arg_map", JSONB(), nullable=True),
            sa.Column("last_delivery_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_error", sa.Text(), nullable=True),
            sa.Column("created_by_id", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        )
        op.create_index("ix_progress_sinks_workspace_id", "progress_sinks", ["workspace_id"])


def downgrade() -> None:
    if _has_table("progress_sinks"):
        op.drop_table("progress_sinks")
    for c in ("addressed_by_id", "addressed_at", "meta", "kind"):
        if _has_column("comments", c):
            op.drop_column("comments", c)
    op.execute("DROP INDEX IF EXISTS uq_issues_repo_creation_key")
    for c in ("creation_key", "plan_updated_by_id", "plan_updated_at", "plan_version"):
        if _has_column("issues", c):
            op.drop_column("issues", c)
    if _has_table("issue_plan_steps"):
        op.drop_table("issue_plan_steps")
