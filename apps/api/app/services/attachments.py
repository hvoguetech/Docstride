"""Attachment upload/link/serve service (atlas #156).

- ``create_attachment`` validates size/type, stores the blob in object storage, and
  writes an unlinked ``Attachment`` row.
- ``link_attachments`` binds uploaded attachments to their source (comment/body) on
  save — idempotent, repo-scoped, ignores ids the caller can't claim.
- ``attachments_for`` / ``serialize`` back the read paths (#157) and the download URL.
"""

from __future__ import annotations

import logging
import uuid as _uuid
from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from ..models.attachment import Attachment, ATTACHMENT_SOURCE_TYPES
from ..services.object_store import blob_store, make_key

logger = logging.getLogger(__name__)

MAX_ATTACHMENT_BYTES = 25 * 1024 * 1024  # 25 MB

# Deny obviously executable/script payloads; everything else (images, pdf, text,
# archives, office docs, …) is allowed. A denylist keeps legitimate bug-report files
# working without an exhaustive allowlist.
_DENIED_EXTENSIONS = {
    "exe", "bat", "cmd", "com", "msi", "scr", "cpl", "jar",
    "sh", "bash", "zsh", "ps1", "psm1", "vbs", "js", "app", "dmg", "deb", "rpm",
}


def _ext(filename: str) -> str:
    return filename.rsplit(".", 1)[-1].lower() if "." in filename else ""


def create_attachment(
    db: Session,
    *,
    repository,
    uploader_id,
    filename: str,
    content_type: Optional[str],
    data: bytes,
) -> Attachment:
    """Validate + store a blob and create an unlinked Attachment row. Raises 400/413."""
    filename = (filename or "file").strip().replace("/", "_") or "file"
    if _ext(filename) in _DENIED_EXTENSIONS:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail=f"File type .{_ext(filename)} is not allowed")
    size = len(data)
    if size == 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Empty file")
    if size > MAX_ATTACHMENT_BYTES:
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                            detail=f"File exceeds {MAX_ATTACHMENT_BYTES // (1024*1024)} MB limit")

    att_id = _uuid.uuid4()
    key = make_key(f"attachments/{repository.id}/{att_id}", filename)
    blob_store.put_bytes(key, data, content_type)

    att = Attachment(
        id=att_id,
        repository_id=repository.id,
        uploader_id=uploader_id,
        filename=filename,
        content_type=content_type,
        size_bytes=size,
        is_image=bool(content_type and content_type.lower().startswith("image/")),
        blob_key=key,
    )
    db.add(att)
    db.commit()
    db.refresh(att)
    return att


def link_attachments(db: Session, *, source_type: str, source_id, attachment_ids, repository) -> list:
    """Bind the given (unlinked) attachments to a source. Idempotent; only claims
    attachments in this repo that are unlinked or already point at this source.
    Flushes but does not commit — the caller owns the transaction."""
    if source_type not in ATTACHMENT_SOURCE_TYPES:
        raise ValueError(f"unknown attachment source_type: {source_type}")
    ids = [a for a in (attachment_ids or []) if a]
    if not ids:
        return []
    rows = (
        db.query(Attachment)
        .filter(Attachment.id.in_(ids), Attachment.repository_id == repository.id)
        .all()
    )
    linked = []
    for a in rows:
        # Don't steal an attachment already bound to a different source.
        if a.source_id is not None and (str(a.source_id) != str(source_id) or a.source_type != source_type):
            continue
        a.source_type = source_type
        a.source_id = source_id
        linked.append(a)
    db.flush()
    return linked


def link_attachments_safe(db: Session, **kwargs) -> None:
    """Best-effort link for call sites where the primary write is already committed —
    an attachment failure must never break commenting/editing."""
    try:
        link_attachments(db, **kwargs)
        db.commit()
    except Exception:
        db.rollback()
        logger.warning("attachment link failed for %s", kwargs.get("source_type"), exc_info=True)


def attachments_for(db: Session, source_type: str, source_id) -> list:
    return (
        db.query(Attachment)
        .filter(Attachment.source_type == source_type, Attachment.source_id == source_id)
        .order_by(Attachment.created_at)
        .all()
    )


def serialized_for(db: Session, source_type: str, source_id, owner: str, repo: str) -> list[dict]:
    """The linked attachments for a source, ready for an API response."""
    return [serialize(a, owner, repo) for a in attachments_for(db, source_type, source_id)]


def download_url(owner: str, repo: str, att: Attachment) -> str:
    """Prefer a short-lived presigned GET (S3); fall back to the access-checked proxy
    route (local driver / no presign)."""
    presigned = None
    try:
        presigned = blob_store.presign_get(att.blob_key, download_name=att.filename)
    except Exception:
        presigned = None
    return presigned or f"/api/v1/repos/{owner}/{repo}/attachments/{att.id}/download"


def serialize(att: Attachment, owner: str, repo: str) -> dict:
    return {
        "id": str(att.id),
        "filename": att.filename,
        "content_type": att.content_type,
        "size": att.size_bytes,
        "is_image": att.is_image,
        "url": download_url(owner, repo, att),
        "created_at": att.created_at,
    }
