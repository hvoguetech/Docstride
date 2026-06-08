"""Document linking API routes for cross-entity document associations."""

from typing import List
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from sqlalchemy import and_

from ..core.database import get_db
from ..middleware.auth import get_current_user
from ..models.user import User
from ..models.repository import Repository
from ..models.document import Document
from ..models.reference import (
    project_document_table,
    release_document_table,
    milestone_document_table,
    group_document_table,
)
from ..schemas.document import DocumentResponse

router = APIRouter()


def get_repository_or_404(owner: str, repo: str, db: Session, current_user: User) -> Repository:
    """Get repository and check permissions."""
    repository = db.query(Repository)\
        .join(User, Repository.owner_id == User.id)\
        .filter(User.username == owner, Repository.name == repo)\
        .first()

    if not repository:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Repository not found"
        )

    if repository.owner_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied"
        )

    return repository


# ── Project-Document links ────────────────────────────────────────────────


@router.post("/projects/{project_id}/documents/{doc_id}")
async def link_document_to_project(
    owner: str,
    repo: str,
    project_id: str,
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Link a document to a project."""
    get_repository_or_404(owner, repo, db, current_user)
    db.execute(
        project_document_table.insert().values(
            project_id=project_id,
            document_id=doc_id,
        )
    )
    db.commit()
    return {"status": "linked"}


@router.delete("/projects/{project_id}/documents/{doc_id}")
async def unlink_document_from_project(
    owner: str,
    repo: str,
    project_id: str,
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Unlink a document from a project."""
    get_repository_or_404(owner, repo, db, current_user)
    db.execute(
        project_document_table.delete().where(
            and_(
                project_document_table.c.project_id == project_id,
                project_document_table.c.document_id == doc_id,
            )
        )
    )
    db.commit()
    return {"status": "unlinked"}


@router.get("/projects/{project_id}/documents", response_model=List[DocumentResponse])
async def list_project_documents(
    owner: str,
    repo: str,
    project_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List all documents linked to a project."""
    get_repository_or_404(owner, repo, db, current_user)
    docs = (
        db.query(Document)
        .join(project_document_table)
        .filter(project_document_table.c.project_id == project_id)
        .all()
    )
    return [DocumentResponse.model_validate(d) for d in docs]


# ── Release-Document links ────────────────────────────────────────────────


@router.post("/releases/{release_id}/documents/{doc_id}")
async def link_document_to_release(
    owner: str,
    repo: str,
    release_id: str,
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Link a document to a release."""
    get_repository_or_404(owner, repo, db, current_user)
    db.execute(
        release_document_table.insert().values(
            release_id=release_id,
            document_id=doc_id,
        )
    )
    db.commit()
    return {"status": "linked"}


@router.delete("/releases/{release_id}/documents/{doc_id}")
async def unlink_document_from_release(
    owner: str,
    repo: str,
    release_id: str,
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Unlink a document from a release."""
    get_repository_or_404(owner, repo, db, current_user)
    db.execute(
        release_document_table.delete().where(
            and_(
                release_document_table.c.release_id == release_id,
                release_document_table.c.document_id == doc_id,
            )
        )
    )
    db.commit()
    return {"status": "unlinked"}


@router.get("/releases/{release_id}/documents", response_model=List[DocumentResponse])
async def list_release_documents(
    owner: str,
    repo: str,
    release_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List all documents linked to a release."""
    get_repository_or_404(owner, repo, db, current_user)
    docs = (
        db.query(Document)
        .join(release_document_table)
        .filter(release_document_table.c.release_id == release_id)
        .all()
    )
    return [DocumentResponse.model_validate(d) for d in docs]


# ── Milestone-Document links ──────────────────────────────────────────────


@router.post("/milestones/{milestone_id}/documents/{doc_id}")
async def link_document_to_milestone(
    owner: str,
    repo: str,
    milestone_id: str,
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Link a document to a milestone."""
    get_repository_or_404(owner, repo, db, current_user)
    db.execute(
        milestone_document_table.insert().values(
            milestone_id=milestone_id,
            document_id=doc_id,
        )
    )
    db.commit()
    return {"status": "linked"}


@router.delete("/milestones/{milestone_id}/documents/{doc_id}")
async def unlink_document_from_milestone(
    owner: str,
    repo: str,
    milestone_id: str,
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Unlink a document from a milestone."""
    get_repository_or_404(owner, repo, db, current_user)
    db.execute(
        milestone_document_table.delete().where(
            and_(
                milestone_document_table.c.milestone_id == milestone_id,
                milestone_document_table.c.document_id == doc_id,
            )
        )
    )
    db.commit()
    return {"status": "unlinked"}


@router.get("/milestones/{milestone_id}/documents", response_model=List[DocumentResponse])
async def list_milestone_documents(
    owner: str,
    repo: str,
    milestone_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List all documents linked to a milestone."""
    get_repository_or_404(owner, repo, db, current_user)
    docs = (
        db.query(Document)
        .join(milestone_document_table)
        .filter(milestone_document_table.c.milestone_id == milestone_id)
        .all()
    )
    return [DocumentResponse.model_validate(d) for d in docs]


# ── Group-Document links ──────────────────────────────────────────────────


@router.post("/groups/{group_id}/documents/{doc_id}")
async def link_document_to_group(
    owner: str,
    repo: str,
    group_id: str,
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Link a document to a group."""
    get_repository_or_404(owner, repo, db, current_user)
    db.execute(
        group_document_table.insert().values(
            group_id=group_id,
            document_id=doc_id,
        )
    )
    db.commit()
    return {"status": "linked"}


@router.delete("/groups/{group_id}/documents/{doc_id}")
async def unlink_document_from_group(
    owner: str,
    repo: str,
    group_id: str,
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Unlink a document from a group."""
    get_repository_or_404(owner, repo, db, current_user)
    db.execute(
        group_document_table.delete().where(
            and_(
                group_document_table.c.group_id == group_id,
                group_document_table.c.document_id == doc_id,
            )
        )
    )
    db.commit()
    return {"status": "unlinked"}


@router.get("/groups/{group_id}/documents", response_model=List[DocumentResponse])
async def list_group_documents(
    owner: str,
    repo: str,
    group_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List all documents linked to a group."""
    get_repository_or_404(owner, repo, db, current_user)
    docs = (
        db.query(Document)
        .join(group_document_table)
        .filter(group_document_table.c.group_id == group_id)
        .all()
    )
    return [DocumentResponse.model_validate(d) for d in docs]
