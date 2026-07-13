"""Attachment upload/download API (atlas #156). Mounted at /repos/{owner}/{repo}.

Direct multipart upload (works on both the local and S3 storage drivers) returning
attachment metadata; the id is then submitted with a comment/body to link it. Download
redirects to a presigned GET when available, else streams the blob (access-checked).
"""

import io

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, status
from fastapi.responses import RedirectResponse, StreamingResponse
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..core.access import ensure_repo_access
from ..middleware.auth import get_current_user_or_api_key
from ..models.user import User
from ..models.repository import Repository
from ..models.attachment import Attachment
from ..services import attachments as attachments_service
from ..services.object_store import blob_store

router = APIRouter()  # mounted at /repos/{owner}/{repo}


def _get_repo(owner: str, repo: str, db: Session, user: User) -> Repository:
    repository = (
        db.query(Repository)
        .join(User, Repository.owner_id == User.id)
        .filter(User.username == owner, Repository.name == repo)
        .first()
    )
    if not repository:
        raise HTTPException(status_code=404, detail="Repository not found")
    ensure_repo_access(repository, user, db)
    return repository


@router.post("/attachments")
async def upload_attachment(
    owner: str,
    repo: str,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Upload a file and get back an attachment id + metadata. The attachment starts
    unlinked; submit its id with a comment/body to link it."""
    repository = _get_repo(owner, repo, db, current_user)
    data = await file.read()
    att = attachments_service.create_attachment(
        db,
        repository=repository,
        uploader_id=current_user.id,
        filename=file.filename or "file",
        content_type=file.content_type,
        data=data,
    )
    return attachments_service.serialize(att, owner, repo)


@router.get("/attachments/{attachment_id}/download")
async def download_attachment(
    owner: str,
    repo: str,
    attachment_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Download an attachment (repo access enforced)."""
    repository = _get_repo(owner, repo, db, current_user)
    att = (
        db.query(Attachment)
        .filter(Attachment.id == attachment_id, Attachment.repository_id == repository.id)
        .first()
    )
    if att is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Attachment not found")

    try:
        presigned = blob_store.presign_get(att.blob_key, download_name=att.filename)
    except Exception:
        presigned = None
    if presigned:
        return RedirectResponse(presigned)

    data = blob_store.get_bytes(att.blob_key)
    return StreamingResponse(
        io.BytesIO(data),
        media_type=att.content_type or "application/octet-stream",
        headers={"Content-Disposition": f'inline; filename="{att.filename}"'},
    )
