"""Telemetry analytics — Phase 0 capture depth (additive columns).

Epic #134 / task #135. All columns additive + nullable (no backfill here):
- agent_trace_events: per-event token split, latency (ended_at/queued_ms),
  error taxonomy, retry chain, turn_index.
- agent_runs: denormalized repository_id/workspace_id, session provenance,
  cost split rollups + cost_is_exact, outcome counts.
- model_prices: cache read/write rates.

Revision ID: 0027
Revises: 0026
"""

from alembic import op
import sqlalchemy as sa


revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # --- agent_trace_events: per-event depth -------------------------------
    # Token split (keep existing `tokens` as the sum for back-compat).
    op.add_column("agent_trace_events", sa.Column("input_tokens", sa.Integer(), nullable=True))
    op.add_column("agent_trace_events", sa.Column("output_tokens", sa.Integer(), nullable=True))
    op.add_column("agent_trace_events", sa.Column("cache_read_tokens", sa.Integer(), nullable=True))
    op.add_column("agent_trace_events", sa.Column("cache_creation_tokens", sa.Integer(), nullable=True))
    # Latency (started_at + duration_ms already exist).
    op.add_column("agent_trace_events", sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("agent_trace_events", sa.Column("queued_ms", sa.Integer(), nullable=True))
    # Error taxonomy (extends the existing is_error boolean).
    op.add_column("agent_trace_events", sa.Column("error_type", sa.String(length=32), nullable=True))
    op.add_column("agent_trace_events", sa.Column("error_code", sa.String(length=64), nullable=True))
    op.add_column("agent_trace_events", sa.Column("error_message_key", sa.String(length=500), nullable=True))
    op.add_column("agent_trace_events", sa.Column("tool_exit_code", sa.Integer(), nullable=True))
    # Retry chain (self-referential).
    op.add_column("agent_trace_events", sa.Column("attempt_number", sa.Integer(), nullable=True))
    op.add_column("agent_trace_events", sa.Column("retry_of_event_id", sa.UUID(), nullable=True))
    op.create_foreign_key(
        op.f("fk_agent_trace_events_retry_of_event_id_agent_trace_events"),
        "agent_trace_events", "agent_trace_events",
        ["retry_of_event_id"], ["id"], ondelete="SET NULL",
    )
    # Turn grouping (assistant reasoning cycle) for cheap turn-level rollups.
    op.add_column("agent_trace_events", sa.Column("turn_index", sa.Integer(), nullable=True))

    # --- agent_runs: denormalized dims + provenance + rollups --------------
    op.add_column("agent_runs", sa.Column("repository_id", sa.UUID(), nullable=True))
    op.add_column("agent_runs", sa.Column("workspace_id", sa.UUID(), nullable=True))
    op.create_foreign_key(
        op.f("fk_agent_runs_repository_id_repositories"),
        "agent_runs", "repositories", ["repository_id"], ["id"], ondelete="SET NULL",
    )
    op.create_foreign_key(
        op.f("fk_agent_runs_workspace_id_workspaces"),
        "agent_runs", "workspaces", ["workspace_id"], ["id"], ondelete="SET NULL",
    )
    op.create_index(op.f("ix_agent_runs_repository_id"), "agent_runs", ["repository_id"])
    op.create_index(op.f("ix_agent_runs_workspace_id"), "agent_runs", ["workspace_id"])
    # Provenance.
    op.add_column("agent_runs", sa.Column("session_source", sa.String(length=32), nullable=True))
    op.add_column("agent_runs", sa.Column("client_version", sa.String(length=64), nullable=True))
    op.add_column("agent_runs", sa.Column("agent_version", sa.String(length=64), nullable=True))
    # Cost split rollups.
    op.add_column("agent_runs", sa.Column("input_tokens", sa.Integer(), nullable=True))
    op.add_column("agent_runs", sa.Column("output_tokens", sa.Integer(), nullable=True))
    op.add_column("agent_runs", sa.Column("cache_read_tokens", sa.Integer(), nullable=True))
    op.add_column("agent_runs", sa.Column("cache_creation_tokens", sa.Integer(), nullable=True))
    op.add_column(
        "agent_runs",
        sa.Column("cost_is_exact", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    # Outcome signal.
    op.add_column("agent_runs", sa.Column("error_count", sa.Integer(), nullable=True))
    op.add_column("agent_runs", sa.Column("tool_call_count", sa.Integer(), nullable=True))
    op.add_column("agent_runs", sa.Column("turn_count", sa.Integer(), nullable=True))
    op.add_column("agent_runs", sa.Column("subagent_count", sa.Integer(), nullable=True))
    op.add_column("agent_runs", sa.Column("spec_stale_at_close", sa.Boolean(), nullable=True))

    # --- model_prices: cache rates -----------------------------------------
    op.add_column("model_prices", sa.Column("cache_read_per_1k", sa.Numeric(precision=12, scale=6), nullable=True))
    op.add_column("model_prices", sa.Column("cache_write_per_1k", sa.Numeric(precision=12, scale=6), nullable=True))


def downgrade() -> None:
    # model_prices
    op.drop_column("model_prices", "cache_write_per_1k")
    op.drop_column("model_prices", "cache_read_per_1k")

    # agent_runs
    op.drop_column("agent_runs", "spec_stale_at_close")
    op.drop_column("agent_runs", "subagent_count")
    op.drop_column("agent_runs", "turn_count")
    op.drop_column("agent_runs", "tool_call_count")
    op.drop_column("agent_runs", "error_count")
    op.drop_column("agent_runs", "cost_is_exact")
    op.drop_column("agent_runs", "cache_creation_tokens")
    op.drop_column("agent_runs", "cache_read_tokens")
    op.drop_column("agent_runs", "output_tokens")
    op.drop_column("agent_runs", "input_tokens")
    op.drop_column("agent_runs", "agent_version")
    op.drop_column("agent_runs", "client_version")
    op.drop_column("agent_runs", "session_source")
    op.drop_index(op.f("ix_agent_runs_workspace_id"), table_name="agent_runs")
    op.drop_index(op.f("ix_agent_runs_repository_id"), table_name="agent_runs")
    op.drop_constraint(op.f("fk_agent_runs_workspace_id_workspaces"), "agent_runs", type_="foreignkey")
    op.drop_constraint(op.f("fk_agent_runs_repository_id_repositories"), "agent_runs", type_="foreignkey")
    op.drop_column("agent_runs", "workspace_id")
    op.drop_column("agent_runs", "repository_id")

    # agent_trace_events
    op.drop_column("agent_trace_events", "turn_index")
    op.drop_constraint(
        op.f("fk_agent_trace_events_retry_of_event_id_agent_trace_events"),
        "agent_trace_events", type_="foreignkey",
    )
    op.drop_column("agent_trace_events", "retry_of_event_id")
    op.drop_column("agent_trace_events", "attempt_number")
    op.drop_column("agent_trace_events", "tool_exit_code")
    op.drop_column("agent_trace_events", "error_message_key")
    op.drop_column("agent_trace_events", "error_code")
    op.drop_column("agent_trace_events", "error_type")
    op.drop_column("agent_trace_events", "queued_ms")
    op.drop_column("agent_trace_events", "ended_at")
    op.drop_column("agent_trace_events", "cache_creation_tokens")
    op.drop_column("agent_trace_events", "cache_read_tokens")
    op.drop_column("agent_trace_events", "output_tokens")
    op.drop_column("agent_trace_events", "input_tokens")
