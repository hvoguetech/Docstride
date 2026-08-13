"""Schemas for release/issue artifacts (presigned upload + shareable links)."""

from typing import Optional
from datetime import datetime
import uuid

from pydantic import BaseModel, Field


class ArtifactInitRequest(BaseModel):
    """Step 1 of upload: register the artifact and get an upload URL."""
    name: str = Field(..., min_length=1, description="Filename, e.g. app-release.apk")
    content_type: Optional[str] = None
    size_bytes: Optional[int] = None
    kind: str = "other"            # apk/aab/binary/archive/other
    platform: Optional[str] = None
    label: Optional[str] = None


class ArtifactInitResponse(BaseModel):
    artifact_id: uuid.UUID
    upload_url: str                # presigned PUT (S3) or tokenized local route
    upload_method: str = "PUT"
    is_presigned: bool             # True = PUT raw bytes to S3; False = PUT to our API (send auth)
    storage_key: str
    expires_in: int


class ArtifactCompleteRequest(BaseModel):
    """Step 3 of upload: finalize after the bytes are uploaded."""
    checksum: Optional[str] = Field(None, description="Client-computed SHA-256 (hex), optional")


class ArtifactUpdate(BaseModel):
    label: Optional[str] = None
    platform: Optional[str] = None
    kind: Optional[str] = None


class ArtifactShareRequest(BaseModel):
    is_public: bool


class ArtifactResponse(BaseModel):
    id: uuid.UUID
    owner_type: str
    owner_id: uuid.UUID
    name: str
    kind: str
    platform: Optional[str] = None
    label: Optional[str] = None
    upload_state: str
    size_bytes: Optional[int] = None
    checksum: Optional[str] = None
    content_type: Optional[str] = None
    is_public: bool
    share_url: Optional[str] = None
    download_url: str
    download_count: int
    uploaded_by: Optional[str] = None
    created_at: datetime
    # Snapshot of the issues this build shipped as fixed (milestone build → its closed issues).
    fixed_issues: list[dict] = []
    fixed_count: int = 0
