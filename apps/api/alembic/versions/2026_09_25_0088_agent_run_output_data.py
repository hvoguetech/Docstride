"""General agentic pipelines (atlas #536): structured per-run output + pipeline input.

Additive + nullable:
- ``agent_runs.output_data`` (JSONB): first-class STRUCTURED per-run output a downstream pipeline
  node references via ``{{ nodes.X.output.field }}`` (distinct from ``outcome``, a human summary).
- ``pipeline_runs.input`` (Text): the pipeline-level goal/payload for a doc-less general run,
  exposed to nodes as ``{{ input }}``.

Revision ID: 0088
Revises: 0087
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0088"
down_revision = "0087"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("agent_runs", sa.Column("output_data", postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.add_column("pipeline_runs", sa.Column("input", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("pipeline_runs", "input")
    op.drop_column("agent_runs", "output_data")
