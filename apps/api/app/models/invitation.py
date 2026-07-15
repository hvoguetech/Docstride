"""Workspace invitation model — invite-by-email (spec 797e1cdd, atlas #272).

An email invitation to join a workspace with a role (+ optional per-project scope).
The raw token is NEVER stored — only ``token_hash`` (sha256 hex of the token). The raw
token lives solely in the invite link; accept resolves by hashing the presented token
and matching here.
"""

from sqlalchemy import Column, String, DateTime, ForeignKey, Index, JSON, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
import uuid

from ..core.database import Base

# Lifecycle. Plain strings (no DB enum), validated at the API layer so create_all on a
# fresh dev DB stays migration-free (matches the project's other status columns).
INVITATION_STATUSES = ("pending", "accepted", "revoked", "expired")


class Invitation(Base):
    __tablename__ = "invitations"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    workspace_id = Column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    email = Column(String(255), nullable=False, index=True)
    role = Column(String(32), nullable=False)
    # Optional per-project scope (repository id strings) granted on accept; null/empty
    # means workspace-wide access per the role.
    project_repo_ids = Column(JSON, nullable=True)

    # sha256 hex of the invite token — the raw token is only in the link, never persisted.
    token_hash = Column(String(128), nullable=False, unique=True)

    status = Column(String(20), nullable=False, default="pending")
    invited_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    accepted_at = Column(DateTime(timezone=True), nullable=True)
    accepted_user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    workspace = relationship("Workspace")
    invited_by = relationship("User", foreign_keys=[invited_by_id])
    accepted_user = relationship("User", foreign_keys=[accepted_user_id])

    __table_args__ = (
        # At most one PENDING invite per (workspace, email) — a PARTIAL unique index so
        # re-inviting after accept/revoke/expiry is still allowed (AC-15).
        Index(
            "uq_invitations_pending_ws_email",
            "workspace_id",
            "email",
            unique=True,
            postgresql_where=text("status = 'pending'"),
        ),
    )

    def __repr__(self) -> str:
        return f"<Invitation(id={self.id}, ws={self.workspace_id}, email={self.email}, status={self.status})>"
