"""External-tracker 2-way sync models (Linear first, then Jira) — atlas #412 / P0 #413.

Three tables back the provider-agnostic sync engine:

- ``WorkspaceLinearConnection`` — per-workspace OAuth connection to a Linear org (mirrors
  ``WorkspaceGitHubOAuth``: encrypted tokens, one per workspace). Jira gets its own
  connection table in P5; the sync engine keys off the ``provider`` discriminator below,
  not off a specific connection table.
- ``IssueSyncLink`` — the provider-discriminated mapping between an atlas entity (an issue
  OR a comment) and its external counterpart. This is the piece ``Issue.external_ref``
  can't provide: ``external_ref`` is a single opaque string with no provider column, so it
  can't tell Linear from Jira from the legacy beads mirror. ``sync_hash`` + ``origin`` are
  the echo-loop guard (we stamp what we wrote; an inbound event whose snapshot hashes to
  the same value is our own write coming back, and is dropped).
- ``ProjectSyncMapping`` — binds an atlas ``Repository`` to one external project/team and
  carries the status/priority/label maps + policy. Jira's per-project customizable
  workflows reuse the same ``status_map``.

``entity_id`` on ``IssueSyncLink`` is polymorphic (an ``issues.id`` or a ``comments.id``
depending on ``entity_type``), so it has no FK — the same pattern as ``Mention`` /
``Attachment`` (see ``mention.py`` / ``attachment.py``). Secrets are Fernet-encrypted via
``core/crypto.py`` into ``*_enc`` Text columns and never returned to clients.
"""

import uuid

from sqlalchemy import (
    Column, String, DateTime, Text, Boolean, ForeignKey, UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from ..core.database import Base


# ── Constants (plain-VARCHAR axes, NOT SQLAlchemy Enums — same rationale as
#    ISSUE_STATUSES in issue.py: comparisons are lowercase and Enum persists the
#    uppercase member NAME). ──────────────────────────────────────────────────────
SYNC_PROVIDERS = ("linear", "jira")
# The two atlas entities that map to an external counterpart.
SYNC_ENTITY_TYPES = ("issue", "comment")
# Which side last wrote the value now stored on the atlas row (drives echo suppression).
SYNC_ORIGINS = ("atlas", "external")
# Direction of the most recent successful sync of a link.
SYNC_DIRECTIONS = ("outbound", "inbound")
# Per-mapping flow of data.
MAPPING_DIRECTIONS = ("both", "push", "pull")
# What happens when the EXTERNAL side closes/completes an issue. ``human_gated`` (default)
# never auto-closes the atlas issue — it surfaces a "ready to close" signal for a human,
# consistent with accountability-sits-with-humans and today's link-only GitHub behavior.
AUTO_CLOSE_POLICIES = ("human_gated", "auto", "ignore")


class WorkspaceLinearConnection(Base):
    """A user-authorized Linear OAuth connection bound to a workspace (one per workspace).

    Mirrors ``WorkspaceGitHubOAuth``: the workspace owner authorizes the platform OAuth
    app, we store the resulting access/refresh tokens (Fernet-encrypted) and act as that
    identity to read/write Linear issues. Platform app credentials (client id/secret,
    webhook secret) live in env — this table holds only the per-workspace grant.
    """

    __tablename__ = "workspace_linear_connection"

    __table_args__ = (
        UniqueConstraint("workspace_id", name="uq_workspace_linear_connection_workspace"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    workspace_id = Column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    linear_org_id = Column(String(64), nullable=True)      # Linear organization id
    linear_org_name = Column(String(255), nullable=True)
    access_token_enc = Column(Text, nullable=False)         # Fernet-encrypted OAuth access token
    refresh_token_enc = Column(Text, nullable=True)         # Fernet-encrypted refresh token
    scope = Column(Text, nullable=True)                     # granted scopes (comma-sep)
    expires_at = Column(DateTime(timezone=True), nullable=True)
    connected_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(),
                        onupdate=func.now(), nullable=False)

    workspace = relationship("Workspace", backref="linear_connection")
    connected_by = relationship("User")

    def __repr__(self) -> str:
        return (f"<WorkspaceLinearConnection(workspace={self.workspace_id}, "
                f"org={self.linear_org_id})>")


class IssueSyncLink(Base):
    """The provider-discriminated mapping between an atlas entity and an external one.

    One row per (provider, entity_type, atlas entity) AND per (provider, entity_type,
    external id) — both directions are unique so lookups are O(1) either way and dedup is
    enforced at the DB. ``entity_id`` is polymorphic (issues.id | comments.id per
    ``entity_type``) so it carries no FK.

    Two hashes back loop-safety. ``sync_hash`` is the FULL canonical content hash — used
    for outbound idempotency (skip a push when nothing changed) and to break the
    inbound→outbound loop (after applying an inbound change we restamp it so the triggered
    push is a no-op). ``echo_hash`` is a NARROW hash over only the fields that round-trip
    faithfully between atlas and the provider (title/body/status) — used to suppress inbound
    echoes: Linear can't represent an atlas issue's ``type``/multi-assignee/dropped-labels,
    so the full hash won't match on an echo, but the core hash will. ``origin`` records which
    side last wrote.
    """

    __tablename__ = "issue_sync_links"

    __table_args__ = (
        UniqueConstraint("provider", "entity_type", "entity_id",
                         name="uq_issue_sync_links_provider_entity"),
        UniqueConstraint("provider", "entity_type", "external_id",
                         name="uq_issue_sync_links_provider_external"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    workspace_id = Column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    provider = Column(String(16), nullable=False, index=True)   # SYNC_PROVIDERS
    entity_type = Column(String(16), nullable=False)            # SYNC_ENTITY_TYPES
    entity_id = Column(UUID(as_uuid=True), nullable=False, index=True)  # polymorphic (no FK)
    external_id = Column(String(255), nullable=False, index=True)
    external_key = Column(String(64), nullable=True)           # human key, e.g. "ENG-45"
    external_url = Column(Text, nullable=True)
    sync_hash = Column(String(64), nullable=True)              # full-content hash: outbound idempotency + loop-break
    echo_hash = Column(String(64), nullable=True)              # core round-trippable hash (title/body/status): inbound echo suppression
    origin = Column(String(16), nullable=True)                 # SYNC_ORIGINS
    last_direction = Column(String(16), nullable=True)         # SYNC_DIRECTIONS
    last_synced_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(),
                        onupdate=func.now(), nullable=False)

    workspace = relationship("Workspace")

    def __repr__(self) -> str:
        return (f"<IssueSyncLink(provider={self.provider}, {self.entity_type}="
                f"{self.entity_id}, external={self.external_key or self.external_id})>")


class ProjectSyncMapping(Base):
    """Binds an atlas Repository to one external project/team + carries the field maps.

    v1 is 1:1 (unique on repository_id + provider). ``status_map`` / ``priority_map`` /
    ``label_map`` are JSONB dicts keyed by the ATLAS value → external value (the reverse
    direction is derived; see services/sync/mapping.py). ``auto_close_policy`` governs
    what an inbound close does to the atlas issue.
    """

    __tablename__ = "project_sync_mappings"

    __table_args__ = (
        UniqueConstraint("repository_id", "provider",
                         name="uq_project_sync_mappings_repository_provider"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    workspace_id = Column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    repository_id = Column(
        UUID(as_uuid=True),
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    provider = Column(String(16), nullable=False)              # SYNC_PROVIDERS
    external_project_id = Column(String(255), nullable=False)  # Linear team id / Jira project key
    external_project_name = Column(String(255), nullable=True)
    status_map = Column(JSONB, nullable=True)                  # {atlas_status: external_state}
    priority_map = Column(JSONB, nullable=True)                # {atlas_priority: external_priority}
    label_map = Column(JSONB, nullable=True)                   # {atlas_label: external_label}
    direction = Column(String(16), nullable=False, server_default="both")   # MAPPING_DIRECTIONS
    auto_close_policy = Column(String(16), nullable=False, server_default="human_gated")
    enabled = Column(Boolean, nullable=False, server_default="true")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(),
                        onupdate=func.now(), nullable=False)

    workspace = relationship("Workspace")
    repository = relationship("Repository")

    def __repr__(self) -> str:
        return (f"<ProjectSyncMapping(repo={self.repository_id}, provider={self.provider}, "
                f"external={self.external_project_id}, enabled={self.enabled})>")
