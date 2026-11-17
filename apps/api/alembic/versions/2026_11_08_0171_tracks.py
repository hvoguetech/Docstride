"""Tracks and phases (docs/agent-loop-plan.md, step 1).

* tracks — a workspace's kinds of delivery (mobile, backend, docs …). A track decides an issue's
  phases. ``parent_track_id`` is carried from day one; "extends" behaviour ships in phase 2.
* phase_templates — a track's phases in order: key, label, owner (agent role / named agent / person),
  what it produces (an artifact or a check), which earlier phases it requires, an optional auto command.
* repositories.default_track_id — the track a repo's issues inherit.
* issues.track_id + issues.phases — an issue's track and a per-issue phase override (set by a person,
  or by a lead agent on subtasks it creates).

Backfill: every workspace gets a default "General" track (implement by a developer agent → review by
the accountable person, the plan's built-in fallback) and every repo in a workspace points at it.
Issues keep ``track_id`` NULL, which means "follow the repo's default track", so changing a repo's
default moves its issues too; a person sets ``track_id`` on one issue to pin it to another track.

Additive.

Revision ID: 0171
Revises: 0170
"""

import json
import uuid

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID


revision = "0171"
down_revision = "0170"
branch_labels = None
depends_on = None


GENERAL_PHASES = [
    {"key": "implement", "label": "Implement", "owner": {"kind": "agent_role", "role": "developer"}},
    {"key": "review", "label": "Review", "owner": {"kind": "person"}},
]


def _has_table(t: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(t)


def _has_column(t: str, c: str) -> bool:
    return c in {col["name"] for col in sa.inspect(op.get_bind()).get_columns(t)}


def upgrade() -> None:
    if not _has_table("tracks"):
        op.create_table(
            "tracks",
            sa.Column("id", UUID(as_uuid=True), primary_key=True),
            sa.Column("workspace_id", UUID(as_uuid=True), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
            sa.Column("key", sa.String(40), nullable=False),
            sa.Column("label", sa.String(80), nullable=False),
            sa.Column("parent_track_id", UUID(as_uuid=True), sa.ForeignKey("tracks.id", ondelete="SET NULL"), nullable=True),
            sa.Column("is_default", sa.Boolean(), nullable=False, server_default="false"),
            sa.Column("sort", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.UniqueConstraint("workspace_id", "key", name="uq_tracks_workspace_key"),
        )
        op.create_index("ix_tracks_workspace_id", "tracks", ["workspace_id"])

    if not _has_table("phase_templates"):
        op.create_table(
            "phase_templates",
            sa.Column("id", UUID(as_uuid=True), primary_key=True),
            sa.Column("track_id", UUID(as_uuid=True), sa.ForeignKey("tracks.id", ondelete="CASCADE"), nullable=False),
            sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("key", sa.String(40), nullable=False),
            sa.Column("label", sa.String(80), nullable=False),
            sa.Column("owner", JSONB(), nullable=False),
            sa.Column("produces", JSONB(), nullable=True),
            sa.Column("requires", JSONB(), nullable=True),
            sa.Column("auto", JSONB(), nullable=True),
            sa.UniqueConstraint("track_id", "key", name="uq_phase_templates_track_key"),
        )
        op.create_index("ix_phase_templates_track_position", "phase_templates", ["track_id", "position"])

    if not _has_column("repositories", "default_track_id"):
        op.add_column("repositories", sa.Column(
            "default_track_id", UUID(as_uuid=True), sa.ForeignKey("tracks.id", ondelete="SET NULL"), nullable=True))

    if not _has_column("issues", "track_id"):
        op.add_column("issues", sa.Column(
            "track_id", UUID(as_uuid=True), sa.ForeignKey("tracks.id", ondelete="SET NULL"), nullable=True))
        op.create_index("ix_issues_track_id", "issues", ["track_id"])
    if not _has_column("issues", "phases"):
        op.add_column("issues", sa.Column("phases", JSONB(), nullable=True))

    _backfill()


def _backfill() -> None:
    """A default "General" track per workspace that has none; the workspace's repos point at it."""
    bind = op.get_bind()
    ws_ids = [r[0] for r in bind.execute(sa.text(
        "SELECT w.id FROM workspaces w WHERE NOT EXISTS (SELECT 1 FROM tracks t WHERE t.workspace_id = w.id)"))]
    for ws_id in ws_ids:
        track_id = uuid.uuid4()
        bind.execute(sa.text(
            "INSERT INTO tracks (id, workspace_id, key, label, is_default, sort) "
            "VALUES (:id, :ws, 'general', 'General', true, 0)"), {"id": track_id, "ws": ws_id})
        for pos, ph in enumerate(GENERAL_PHASES):
            bind.execute(sa.text(
                "INSERT INTO phase_templates (id, track_id, position, key, label, owner) "
                "VALUES (:id, :track, :pos, :key, :label, CAST(:owner AS JSONB))"),
                {"id": uuid.uuid4(), "track": track_id, "pos": pos, "key": ph["key"], "label": ph["label"],
                 "owner": json.dumps(ph["owner"])})
    bind.execute(sa.text(
        "UPDATE repositories r SET default_track_id = t.id FROM tracks t "
        "WHERE t.workspace_id = r.workspace_id AND t.is_default AND r.default_track_id IS NULL"))


def downgrade() -> None:
    if _has_column("issues", "phases"):
        op.drop_column("issues", "phases")
    if _has_column("issues", "track_id"):
        op.drop_index("ix_issues_track_id", table_name="issues")
        op.drop_column("issues", "track_id")
    if _has_column("repositories", "default_track_id"):
        op.drop_column("repositories", "default_track_id")
    if _has_table("phase_templates"):
        op.drop_index("ix_phase_templates_track_position", table_name="phase_templates")
        op.drop_table("phase_templates")
    if _has_table("tracks"):
        op.drop_index("ix_tracks_workspace_id", table_name="tracks")
        op.drop_table("tracks")
