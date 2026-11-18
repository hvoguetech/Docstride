"""Attachment upload/link/serve service (atlas #156).

- ``create_attachment`` validates size/type, stores the blob in object storage, and
  writes an unlinked ``Attachment`` row.
- ``link_attachments`` binds uploaded attachments to their source (comment/body) on
  save — idempotent, repo-scoped, ignores ids the caller can't claim.
- ``attachments_for`` / ``serialize`` back the read paths (#157) and the download URL.
"""

from __future__ import annotations

import hashlib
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
    repository=None,
    workspace=None,
    uploader_id,
    filename: str,
    content_type: Optional[str],
    data: bytes,
    commit: bool = True,
) -> Attachment:
    """Validate + store a blob and create an unlinked Attachment row. Raises 400/413.

    The file belongs to ``repository`` (issues, repo documents) or, when there is none, to ``workspace``
    (workspace documents)."""
    if repository is None and workspace is None:
        raise ValueError("an attachment needs a repository or a workspace")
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
    scope = f"{repository.id}" if repository is not None else f"ws-{workspace.id}"
    key = make_key(f"attachments/{scope}/{att_id}", filename)
    blob_store.put_bytes(key, data, content_type)

    att = Attachment(
        id=att_id,
        repository_id=repository.id if repository is not None else None,
        workspace_id=workspace.id if workspace is not None else None,
        uploader_id=uploader_id,
        filename=filename,
        content_type=content_type,
        size_bytes=size,
        is_image=bool(content_type and content_type.lower().startswith("image/")),
        blob_key=key,
        asset_id=att_id,
        version=1,
        status="current",
        sha256=hashlib.sha256(data).hexdigest(),
    )
    db.add(att)
    if commit:
        db.commit()
        db.refresh(att)
    else:
        db.flush()
    return att


def link_attachments(db: Session, *, source_type: str, source_id, attachment_ids, repository=None,
                     workspace=None, uploader_id=None) -> list:
    """Bind the given (unlinked) attachments to a source. Idempotent; only claims
    attachments in this repo (or, for a workspace document, this workspace) that are unlinked or
    already point at this source. ``uploader_id`` narrows the claim to files that person uploaded.
    Flushes but does not commit — the caller owns the transaction."""
    if source_type not in ATTACHMENT_SOURCE_TYPES:
        raise ValueError(f"unknown attachment source_type: {source_type}")
    ids = [a for a in (attachment_ids or []) if a]
    if not ids:
        return []
    q = db.query(Attachment).filter(Attachment.id.in_(ids))
    if repository is not None:
        q = q.filter(Attachment.repository_id == repository.id)
    elif workspace is not None:
        q = q.filter(Attachment.workspace_id == workspace.id)
    else:
        return []
    if uploader_id is not None:
        q = q.filter(Attachment.uploader_id == uploader_id)
    rows = q.all()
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
    kind = att.kind or "file"
    return _serialize(att, download_url(owner, repo, att) if kind == "file" else None)


def workspace_download_url(slug: str, doc_id, att: Attachment) -> str:
    """Like ``download_url`` for a file on a workspace document's comment: a presigned GET when the
    store can make one, else the access-checked route on the document."""
    presigned = None
    try:
        presigned = blob_store.presign_get(att.blob_key, download_name=att.filename)
    except Exception:
        presigned = None
    return presigned or f"/api/v1/workspaces/{slug}/documents/{doc_id}/attachments/{att.id}/download"


def serialize_workspace(att: Attachment, slug: str, doc_id) -> dict:
    kind = att.kind or "file"
    return _serialize(att, workspace_download_url(slug, doc_id, att) if kind == "file" else None)


def workspace_serialized_by_comment(db: Session, comment_ids, slug: str, doc_id) -> dict:
    """{comment id (str): [serialized files]} for a document's comments, in one query."""
    ids = list(comment_ids)
    if not ids:
        return {}
    rows = (
        db.query(Attachment)
        .filter(Attachment.source_type == "doc_comment", Attachment.source_id.in_(ids))
        .order_by(Attachment.created_at, Attachment.filename)   # upload order; the name settles a tie
        .all()
    )
    out: dict = {}
    for a in rows:
        out.setdefault(str(a.source_id), []).append(serialize_workspace(a, slug, doc_id))
    return out


def _serialize(att: Attachment, file_url) -> dict:
    kind = att.kind or "file"
    return {
        "id": str(att.id),
        "kind": kind,
        "filename": att.filename,
        "title": att.title,
        "content_type": att.content_type,
        "size": att.size_bytes,
        "is_image": att.is_image if kind == "file" else False,
        # file → download URL; link → the external URL; document → in-app path to the pinned version
        "url": file_url if kind == "file" else att.url,
        "document_id": str(att.document_id) if att.document_id else None,
        "revision_number": att.revision_number,
        "created_at": att.created_at,
        # Versions (part I) — meaningful for files; documents/links are always v1, current.
        "asset_id": str(att.logical_id),
        "version": att.version or 1,
        "status": att.status or "current",
        "note": att.note,
    }


# ── attach from inside Atlas (no upload from the computer) ────────────────────────


def _repo_workspace_id(repository):
    return getattr(repository, "workspace_id", None)


def _latest_version(db: Session, asset):
    from ..models.file import FileVersion
    q = db.query(FileVersion).filter(FileVersion.file_asset_id == asset.id)
    if asset.current_version_id:
        v = q.filter(FileVersion.id == asset.current_version_id).first()
        if v:
            return v
    return q.order_by(FileVersion.version_number.desc()).first()


def attach_existing_file(db: Session, *, repository, uploader_id, source: str, source_id) -> Attachment:
    """Attach a file that already lives in Atlas — a workspace file, a file already attached in this
    repo, or an issue artifact. The bytes are COPIED into a new attachment so it stays valid if the
    original is later deleted (attachments are independent, like an upload)."""
    from ..models.artifact import Artifact
    from ..models.file import FileAsset

    def _not_found():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found")

    if source == "workspace_file":
        asset = db.query(FileAsset).filter(FileAsset.id == source_id).first()
        if asset is None:
            _not_found()
        ws_id = _repo_workspace_id(repository)
        if not (asset.repository_id == repository.id or (ws_id is not None and asset.workspace_id == ws_id)):
            _not_found()
        ver = _latest_version(db, asset)
        if ver is None:
            _not_found()
        name, ctype, key = asset.name, ver.mime_type, ver.storage_key
    elif source == "artifact":
        art = db.query(Artifact).filter(Artifact.id == source_id, Artifact.repository_id == repository.id).first()
        if art is None or not art.file_asset_id:
            _not_found()
        asset = db.query(FileAsset).filter(FileAsset.id == art.file_asset_id).first()
        ver = _latest_version(db, asset) if asset else None
        if ver is None:
            _not_found()
        name, ctype, key = (art.label or asset.name), (ver.mime_type or art.content_type), ver.storage_key
    elif source == "attachment":
        src = db.query(Attachment).filter(Attachment.id == source_id, Attachment.repository_id == repository.id).first()
        if src is None or (src.kind or "file") != "file" or not src.blob_key:
            _not_found()
        name, ctype, key = src.filename, src.content_type, src.blob_key
    else:
        raise HTTPException(status_code=422, detail="source must be workspace_file, artifact or attachment")

    try:
        data = blob_store.get_bytes(key)
    except Exception:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="That file's contents are no longer available")
    return create_attachment(db, repository=repository, uploader_id=uploader_id, filename=name,
                             content_type=ctype, data=data)


def attach_document(db: Session, *, repository, uploader_id, document_id, revision_number: Optional[int]) -> Attachment:
    """Attach a document as a version-pinned card (the current version unless one is given)."""
    from ..models.document import Document, DocumentRevision
    from ..models.workspace import Workspace

    doc = db.query(Document).filter(Document.id == document_id).first()
    ws_id = _repo_workspace_id(repository)
    if doc is None or not (doc.repository_id == repository.id or (ws_id is not None and doc.workspace_id == ws_id)):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    if revision_number is None:
        revision_number = (db.query(DocumentRevision.revision_number)
                           .filter(DocumentRevision.id == doc.current_revision_id).scalar())
    else:
        exists = (db.query(DocumentRevision.id)
                  .filter(DocumentRevision.document_id == doc.id,
                          DocumentRevision.revision_number == revision_number).first())
        if not exists:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Version {revision_number} not found")
    slug = db.query(Workspace.slug).filter(Workspace.id == (doc.workspace_id or ws_id)).scalar() if (doc.workspace_id or ws_id) else None
    path = f"/workspaces/{slug}/docs/{doc.id}" if slug else f"/{repository.owner.username}/{repository.name}/docs/{doc.id}"
    if revision_number is not None:
        path += f"?v={revision_number}"
    att_id = _uuid.uuid4()
    att = Attachment(id=att_id, asset_id=att_id, repository_id=repository.id, uploader_id=uploader_id, kind="document",
                     filename=doc.title[:512], title=doc.title[:512], document_id=doc.id,
                     revision_number=revision_number, url=path, size_bytes=0, is_image=False)
    db.add(att)
    db.commit()
    db.refresh(att)
    return att


def attach_link(db: Session, *, repository, uploader_id, url: str, title: Optional[str]) -> Attachment:
    """Attach an external link (Figma, Drive, a spec elsewhere) as a titled card."""
    from urllib.parse import urlparse
    url = (url or "").strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise HTTPException(status_code=422, detail="Enter a full http(s) link")
    label = (title or "").strip() or parsed.netloc + (parsed.path if parsed.path not in ("", "/") else "")
    att_id = _uuid.uuid4()
    att = Attachment(id=att_id, asset_id=att_id, repository_id=repository.id, uploader_id=uploader_id, kind="link",
                     filename=label[:512], title=label[:512], url=url, size_bytes=0, is_image=False)
    db.add(att)
    db.commit()
    db.refresh(att)
    return att
