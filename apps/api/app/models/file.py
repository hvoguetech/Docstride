"""File models for binary file management with versioning."""

from sqlalchemy import Column, String, DateTime, ForeignKey, Integer, BigInteger, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
import uuid

from ..core.database import Base


class FileAsset(Base):
    """File asset model for managing file metadata."""

    __tablename__ = "file_assets"

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True
    )
    # A file belongs to a repo OR (docs-decoupling) directly to a workspace — exactly one is set.
    # Nullable repository_id mirrors folders/documents (migration 0071); workspace-scoped files live
    # in workspace folders and surface in the workspace Documents page.
    repository_id = Column(
        UUID(as_uuid=True),
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=True,
        index=True
    )
    workspace_id = Column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=True,
        index=True
    )
    folder_id = Column(
        UUID(as_uuid=True),
        ForeignKey("folders.id", ondelete="CASCADE"),
        nullable=True,  # null = root folder
        index=True
    )
    name = Column(
        String(255),
        nullable=False,
        index=True
    )
    current_version_id = Column(
        UUID(as_uuid=True),
        # ForeignKey will be added after FileVersion is defined
        nullable=True,  # null until first version is uploaded
        index=True
    )
    uploader_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=False,
        index=True
    )
    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False
    )

    # Relationships
    repository = relationship("Repository", backref="file_assets")
    workspace = relationship("Workspace", backref="file_assets")
    folder = relationship("Folder", backref="file_assets")
    uploader = relationship("User", backref="uploaded_files")
    # current_version will be added after FileVersion

    def __repr__(self) -> str:
        return f"<FileAsset(id={self.id}, name={self.name})>"


class FileVersion(Base):
    """File version model for immutable file version history."""

    __tablename__ = "file_versions"

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True
    )
    file_asset_id = Column(
        UUID(as_uuid=True),
        ForeignKey("file_assets.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    version_number = Column(
        Integer,
        nullable=False,
        index=True
    )
    storage_key = Column(
        String(500),  # S3 key or local path
        nullable=False,
        unique=True,
        index=True
    )
    mime_type = Column(
        String(100),
        nullable=False
    )
    size_bytes = Column(
        BigInteger,
        nullable=False
    )
    checksum = Column(
        String(64),  # SHA-256 hash
        nullable=False,
        index=True
    )
    uploader_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=False,
        index=True
    )
    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )

    # Relationships
    file_asset = relationship("FileAsset", backref="versions")
    uploader = relationship("User", backref="file_uploads")

    # Unique version number per file asset
    __table_args__ = (
        UniqueConstraint("file_asset_id", "version_number", name="uq_file_version_number"),
    )

    def __repr__(self) -> str:
        return f"<FileVersion(id={self.id}, file_asset_id={self.file_asset_id}, version={self.version_number})>"


# Note: current_version_id FK is already defined in FileAsset class.
# The relationship is configured via backref on FileVersion.