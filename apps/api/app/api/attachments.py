"""Attachment upload/download API (atlas #156). Mounted at /repos/{owner}/{repo}.

Direct multipart upload (works on both the local and S3 storage drivers) returning
attachment metadata; the id is then submitted with a comment/body to link it. Download
redirects to a presigned GET when available, else streams the blob (access-checked).
"""

import io
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, status
from pydantic import BaseModel, Field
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


class FromFileIn(BaseModel):
    source: str = Field(..., description="workspace_file | attachment | artifact")
    id: str


class DocumentAttachIn(BaseModel):
    document_id: str
    revision_number: Optional[int] = Field(None, ge=0)


class LinkAttachIn(BaseModel):
    url: str = Field(..., max_length=2000)
    title: Optional[str] = Field(None, max_length=512)


@router.post("/attachments/from-file")
async def attach_from_file(owner: str, repo: str, body: FromFileIn, db: Session = Depends(get_db),
                           current_user: User = Depends(get_current_user_or_api_key)):
    """Attach a file that's already in Atlas (workspace file, issue artifact, or an earlier
    attachment) without re-uploading — the bytes are copied into a new, unlinked attachment."""
    repository = _get_repo(owner, repo, db, current_user)
    att = attachments_service.attach_existing_file(db, repository=repository, uploader_id=current_user.id,
                                                   source=body.source, source_id=body.id)
    return attachments_service.serialize(att, owner, repo)


@router.post("/attachments/document")
async def attach_document(owner: str, repo: str, body: DocumentAttachIn, db: Session = Depends(get_db),
                          current_user: User = Depends(get_current_user_or_api_key)):
    """Attach a workspace document as a version-pinned card (current version unless given)."""
    repository = _get_repo(owner, repo, db, current_user)
    att = attachments_service.attach_document(db, repository=repository, uploader_id=current_user.id,
                                              document_id=body.document_id, revision_number=body.revision_number)
    return attachments_service.serialize(att, owner, repo)


@router.post("/attachments/link")
async def attach_link(owner: str, repo: str, body: LinkAttachIn, db: Session = Depends(get_db),
                      current_user: User = Depends(get_current_user_or_api_key)):
    """Attach an external link (Figma, Google Drive, …) as a titled card."""
    repository = _get_repo(owner, repo, db, current_user)
    att = attachments_service.attach_link(db, repository=repository, uploader_id=current_user.id,
                                          url=body.url, title=body.title)
    return attachments_service.serialize(att, owner, repo)


@router.get("/attachments/attachable")
async def attachable(owner: str, repo: str, issue_number: Optional[int] = None, db: Session = Depends(get_db),
                     current_user: User = Depends(get_current_user_or_api_key)):
    """What the 'Attach from Atlas' picker can offer: the workspace's documents and files, and —
    when ``issue_number`` is given — files already on that issue (its body/comment attachments and
    artifacts)."""
    from sqlalchemy import or_
    from ..models.artifact import Artifact
    from ..models.document import Document, DocumentRevision
    from ..models.file import FileAsset, FileVersion
    from ..models.issue import Comment, Issue

    repository = _get_repo(owner, repo, db, current_user)
    ws_id = repository.workspace_id
    scope_docs = Document.repository_id == repository.id
    scope_files = FileAsset.repository_id == repository.id
    if ws_id is not None:
        scope_docs = or_(scope_docs, Document.workspace_id == ws_id)
        scope_files = or_(scope_files, FileAsset.workspace_id == ws_id)

    docs = (db.query(Document.id, Document.title, DocumentRevision.revision_number)
            .outerjoin(DocumentRevision, DocumentRevision.id == Document.current_revision_id)
            .filter(scope_docs, Document.is_template.is_(False))
            .order_by(Document.updated_at.desc()).limit(300).all())
    files = []
    for asset in db.query(FileAsset).filter(scope_files).order_by(FileAsset.updated_at.desc()).limit(300).all():
        ver = db.query(FileVersion).filter(FileVersion.id == asset.current_version_id).first() if asset.current_version_id else None
        files.append({"id": str(asset.id), "name": asset.name,
                      "size": ver.size_bytes if ver else None, "content_type": ver.mime_type if ver else None})

    issue_files = []
    if issue_number is not None:
        issue = db.query(Issue).filter(Issue.repository_id == repository.id, Issue.number == issue_number).first()
        if issue is not None:
            comment_ids = [c for (c,) in db.query(Comment.id).filter(Comment.issue_id == issue.id).all()]
            atts = (db.query(Attachment)
                    .filter(Attachment.repository_id == repository.id,
                            or_(Attachment.kind.is_(None), Attachment.kind == "file"),
                            or_((Attachment.source_type == "issue_body") & (Attachment.source_id == issue.id),
                                (Attachment.source_type == "issue_comment") & (Attachment.source_id.in_(comment_ids or [None]))))
                    .order_by(Attachment.created_at.desc()).all())
            issue_files += [{"source": "attachment", "id": str(a.id), "name": a.filename, "size": a.size_bytes,
                             "content_type": a.content_type} for a in atts]
            for art in (db.query(Artifact).filter(Artifact.repository_id == repository.id, Artifact.owner_type == "issue",
                                                  Artifact.owner_id == issue.id, Artifact.upload_state == "ready").all()):
                asset = db.query(FileAsset).filter(FileAsset.id == art.file_asset_id).first() if art.file_asset_id else None
                issue_files.append({"source": "artifact", "id": str(art.id), "name": art.label or (asset.name if asset else "artifact"),
                                    "size": None, "content_type": art.content_type})
    return {
        "documents": [{"id": str(i), "title": t, "current_revision_number": n} for i, t, n in docs],
        "files": files,
        "issue_files": issue_files,
    }


@router.get("/attachments/document-versions")
async def attachable_document_versions(owner: str, repo: str, document_id: str, db: Session = Depends(get_db),
                                       current_user: User = Depends(get_current_user_or_api_key)):
    """Published versions of a workspace document, for the picker's version select (newest first)."""
    from sqlalchemy import or_
    from ..models.document import Document, DocumentRevision
    repository = _get_repo(owner, repo, db, current_user)
    scope = Document.repository_id == repository.id
    if repository.workspace_id is not None:
        scope = or_(scope, Document.workspace_id == repository.workspace_id)
    doc = db.query(Document).filter(Document.id == document_id, scope).first()
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    revs = (db.query(DocumentRevision).filter(DocumentRevision.document_id == doc.id)
            .order_by(DocumentRevision.revision_number.desc()).all())
    return [{"revision_number": r.revision_number, "summary": r.summary, "created_at": r.created_at,
             "is_live": r.id == doc.current_revision_id}
            for r in revs if r.id != doc.draft_revision_id]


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
    if (att.kind or "file") != "file" or not att.blob_key:
        # Document / link attachments have no blob — send the caller to what they point at.
        if att.url:
            return RedirectResponse(att.url)
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Nothing to download")

    # An agent downloading an issue file counts as reading it (docs/agent-work-journal-plan.md, part I).
    from ..services import issue_files
    issue_files.log_download(db, att, current_user)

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
