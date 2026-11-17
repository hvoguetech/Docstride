"""Checks (docs/agent-loop-plan.md, step 3).

* checks — a verification result as data: kind (unit tests, e2e, device test, lint, CI, manual QA, AC
  verification), what it ran against (an artifact or a commit), who ran it, pass / fail / error / skipped,
  a summary, an optional report artifact, and optionally the acceptance criterion it verifies. A failed
  check opens the next round (``opened_round_id``).
* acceptance_criteria.verified_by_check_id — the check that last decided an AC (evidence text stays for
  older rows).
* workspaces.round_check_in_after — after this many rounds a failed check waits for the accountable person
  before the next round starts (NULL → 3, 0 → never ask).

Additive.

Revision ID: 0173
Revises: 0172
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID


revision = "0173"
down_revision = "0172"
branch_labels = None
depends_on = None


def _has_table(t: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(t)


def _has_column(t: str, c: str) -> bool:
    return c in {col["name"] for col in sa.inspect(op.get_bind()).get_columns(t)}


def upgrade() -> None:
    if not _has_table("checks"):
        op.create_table(
            "checks",
            sa.Column("id", UUID(as_uuid=True), primary_key=True),
            sa.Column("issue_id", UUID(as_uuid=True), sa.ForeignKey("issues.id", ondelete="CASCADE"), nullable=False),
            sa.Column("round_id", UUID(as_uuid=True), sa.ForeignKey("issue_rounds.id", ondelete="SET NULL"), nullable=True),
            sa.Column("phase_key", sa.String(40), nullable=True),
            sa.Column("kind", sa.String(40), nullable=False),
            sa.Column("target", JSONB(), nullable=True),
            sa.Column("run_by_id", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("run_id", UUID(as_uuid=True), nullable=True),
            sa.Column("status", sa.String(16), nullable=False),
            sa.Column("summary", sa.Text(), nullable=True),
            sa.Column("report_artifact_id", UUID(as_uuid=True), sa.ForeignKey("artifacts.id", ondelete="SET NULL"), nullable=True),
            sa.Column("acceptance_criterion_id", UUID(as_uuid=True),
                      sa.ForeignKey("acceptance_criteria.id", ondelete="SET NULL"), nullable=True),
            sa.Column("opened_round_id", UUID(as_uuid=True), sa.ForeignKey("issue_rounds.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        )
        op.create_index("ix_checks_issue_created", "checks", ["issue_id", "created_at"])
        op.create_index("ix_checks_round_id", "checks", ["round_id"])
    if not _has_column("acceptance_criteria", "verified_by_check_id"):
        op.add_column("acceptance_criteria", sa.Column("verified_by_check_id", UUID(as_uuid=True), nullable=True))
        op.create_foreign_key("acceptance_criteria_verified_by_check_id_fkey", "acceptance_criteria", "checks",
                              ["verified_by_check_id"], ["id"], ondelete="SET NULL")
    if not _has_column("workspaces", "round_check_in_after"):
        op.add_column("workspaces", sa.Column("round_check_in_after", sa.Integer(), nullable=True))


def downgrade() -> None:
    if _has_column("workspaces", "round_check_in_after"):
        op.drop_column("workspaces", "round_check_in_after")
    if _has_column("acceptance_criteria", "verified_by_check_id"):
        op.drop_constraint("acceptance_criteria_verified_by_check_id_fkey", "acceptance_criteria", type_="foreignkey")
        op.drop_column("acceptance_criteria", "verified_by_check_id")
    if _has_table("checks"):
        op.drop_index("ix_checks_round_id", table_name="checks")
        op.drop_index("ix_checks_issue_created", table_name="checks")
        op.drop_table("checks")
