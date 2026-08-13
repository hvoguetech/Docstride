"""Artifact model — build artifacts (APK/AAB/binaries) attached to releases or issues.

A thin polymorphic association over FileAsset/FileVersion (the storage + versioning
layer, which already models checksum/size/immutable versions). Carries
artifact-specific metadata and an optional public share token for shareable links.
"""

from sqlalchemy import Column, String, DateTime, ForeignKey, Integer, Boolean, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
import uuid

from ..core.database import Base

ARTIFACT_OWNER_TYPES = ("release", "issue", "milestone")
ARTIFACT_KINDS = ("apk", "aab", "binary", "archive", "other")
ARTIFACT_STATES = ("pending", "ready", "failed")


class Artifact(Base):
    """A build artifact attached to a release or an issue."""

    __tablename__ = "artifacts"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    repository_id = Column(
        UUID(as_uuid=True),
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    file_asset_id = Column(
        UUID(as_uuid=True),
        ForeignKey("file_assets.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Polymorphic owner — a release or an issue (both in this repo).
    owner_type = Column(String(20), nullable=False, index=True)   # 'release' | 'issue'
    owner_id = Column(UUID(as_uuid=True), nullable=False, index=True)  # Release.id | Issue.id

    kind = Column(String(20), nullable=False, default="other")    # apk/aab/binary/archive/other
    platform = Column(String(40), nullable=True)                  # android/ios/web/linux/...
    label = Column(String(255), nullable=True)
    content_type = Column(String(100), nullable=True)             # captured at init, for the FileVersion
    upload_state = Column(String(20), nullable=False, default="pending")  # pending/ready/failed

    is_public = Column(Boolean, nullable=False, default=False)
    share_token = Column(String(64), nullable=True, unique=True, index=True)
    download_count = Column(Integer, nullable=False, default=0)

    created_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    repository = relationship("Repository")
    file_asset = relationship("FileAsset")
    created_by = relationship("User")

    def __repr__(self) -> str:
        return f"<Artifact(id={self.id}, owner={self.owner_type}:{self.owner_id}, state={self.upload_state})>"


class ArtifactFixedIssue(Base):
    """Snapshot of the issues an artifact shipped as fixed — captured at ``complete`` time (for a
    milestone build, the milestone's closed issues then). Records exactly which issues a given build
    contains, so 'which issues are fixed in this APK' is answerable per-artifact and survives later
    issue re-opens/reassignments. One build → many fixed issues."""

    __tablename__ = "artifact_fixed_issues"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    artifact_id = Column(
        UUID(as_uuid=True), ForeignKey("artifacts.id", ondelete="CASCADE"), nullable=False, index=True,
    )
    issue_id = Column(
        UUID(as_uuid=True), ForeignKey("issues.id", ondelete="CASCADE"), nullable=False, index=True,
    )
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (UniqueConstraint("artifact_id", "issue_id", name="uq_artifact_fixed_issue"),)
