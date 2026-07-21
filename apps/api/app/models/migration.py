"""Lovable → Vercel + own Supabase migration — the ``Migration`` record (spec v3, doc 06e914ee).

A first-class, resumable record of one app migration off Lovable onto the user's own
infrastructure. Own table (``lovable_migrations``) so it's prod-safe on the Alembic-adopted DB
(a brand-new table, not a column added to an existing one). A run of the migration-family
RunEngines (``migration_detect``, …) reads and advances this row via
``engine_input = {"migration_id": ...}`` — the same rehydrate-from-run pattern every engine uses.

The SOURCE app lives in an external Lovable GitHub repo (``source_repo``); ``repository_id`` is
just the atlas repo the migration is scoped to for routing/permissions.
"""

from __future__ import annotations

import uuid

from sqlalchemy import Column, String, Text, DateTime, ForeignKey, Index
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.sql import func

from ..core.database import Base

# Ordered pipeline stages (spec v3). Plain strings (no DB enum) so create_all on a fresh dev DB
# stays migration-free; validated at the API layer — mirrors RUN_STATUSES/EVENT_TYPES.
MIGRATION_STAGES = ("connect", "detect", "plan", "provision", "transfer", "codemod", "deploy")
# Overall lifecycle. ``blocked`` = Detect could not obtain extraction access (awaiting a human to
# connect Supabase / provide creds — the Situation-B gate).
MIGRATION_STATUSES = ("created", "running", "blocked", "paused", "live", "rolled_back", "failed")
# Irreversible-cutover marker: rollback is clean only while ``pre_cutover``.
MIGRATION_PHASES = ("pre_cutover", "post_cutover")


class Migration(Base):
    """One Lovable → Vercel + own-Supabase migration (spec v3)."""

    __tablename__ = "lovable_migrations"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)

    # Atlas scoping (routing + permissions). Nullable/SET NULL to survive repo deletion.
    repository_id = Column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="SET NULL"),
        nullable=True, index=True,
    )
    workspace_id = Column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="SET NULL"),
        nullable=True, index=True,
    )
    created_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True, index=True,
    )

    # Source: the Lovable app's GitHub repo ("owner/name") + optional ref.
    source_repo = Column(String(512), nullable=False)
    source_ref = Column(String(255), nullable=True)

    # Lifecycle.
    status = Column(String(20), nullable=False, default="created", index=True)
    current_stage = Column(String(20), nullable=False, default="connect")
    phase = Column(String(20), nullable=False, default="pre_cutover")

    # Detect output: {archetype, backend, situation, key_scheme, services, needs_credentials, notes}.
    detected = Column(JSONB, nullable=True)
    # Provision output: {supabase_ref, supabase_url, vercel_project_id, vercel_project_name}.
    target = Column(JSONB, nullable=True)
    # Encrypted JSON of target-side credentials (Vercel token, Supabase Management token, …).
    # Never returned by the API; decrypted only at execution time (NFR-4).
    target_secrets_enc = Column(Text, nullable=True)
    # Per-stage progress: {stage: {status, run_id, artifacts, error}} — keyed by stage so a
    # re-run of a stage converges (idempotency) rather than duplicating.
    stages = Column(JSONB, nullable=False, default=dict)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False,
    )


Index("ix_lovable_migrations_repo_status", Migration.repository_id, Migration.status)
