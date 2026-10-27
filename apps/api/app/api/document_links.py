"""Document linking API routes for cross-entity document associations."""

from typing import List
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from sqlalchemy import and_

from ..core.database import get_db
from ..core.access import ensure_repo_access
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..models.user import User
from ..models.repository import Repository
from ..models.document import Document
from ..models.project import Project
from ..models.release import Release
from ..models.issue import Milestone
from ..models.group import Group
from ..models.reference import (
    project_document_table,
    release_document_table,
    milestone_document_table,
    group_document_table,
    document_reference_table,
)
from ..schemas.document import DocumentResponse

router = APIRouter()


def _get_or_404(db: Session, model, obj_id: str, label: str):
    """Fetch a row by id or raise 404."""
    obj = db.query(model).filter(model.id == obj_id).first()
    if not obj:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"{label} not found",
        )
    return obj


def _link_exists(db: Session, table, **filters) -> bool:
    """Return True if an association row already exists for the given columns."""
    conditions = [getattr(table.c, col) == val for col, val in filters.items()]
    return db.execute(table.select().where(and_(*conditions))).first() is not None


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

    ensure_repo_access(repository, current_user, db)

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
    """Link a document to a project (idempotent)."""
    get_repository_or_404(owner, repo, db, current_user)
    _get_or_404(db, Project, project_id, "Project")
    _get_or_404(db, Document, doc_id, "Document")
    if not _link_exists(db, project_document_table, project_id=project_id, document_id=doc_id):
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
    """Link a document to a release (idempotent)."""
    get_repository_or_404(owner, repo, db, current_user)
    _get_or_404(db, Release, release_id, "Release")
    _get_or_404(db, Document, doc_id, "Document")
    if not _link_exists(db, release_document_table, release_id=release_id, document_id=doc_id):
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
    """Link a document to a milestone (idempotent)."""
    get_repository_or_404(owner, repo, db, current_user)
    _get_or_404(db, Milestone, milestone_id, "Milestone")
    _get_or_404(db, Document, doc_id, "Document")
    if not _link_exists(db, milestone_document_table, milestone_id=milestone_id, document_id=doc_id):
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
    """Link a document to a group (idempotent)."""
    get_repository_or_404(owner, repo, db, current_user)
    _get_or_404(db, Group, group_id, "Group")
    _get_or_404(db, Document, doc_id, "Document")
    if not _link_exists(db, group_document_table, group_id=group_id, document_id=doc_id):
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


# ── Document-to-document references (backlink graph) ──────────────────────────


@router.post("/documents/{doc_id}/references/{referenced_doc_id}", status_code=status.HTTP_201_CREATED)
async def add_document_reference(
    owner: str,
    repo: str,
    doc_id: str,
    referenced_doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Create an outgoing reference from one document to another (idempotent).

    Organizational action (like linking related specs) — allowed for agents via API key,
    not just human sessions."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    if doc_id == referenced_doc_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A document cannot reference itself",
        )
    # Both documents must be addressable from this repository (its own docs or its workspace's).
    from ..core.doc_access import doc_scope
    for did, label in ((doc_id, "Document"), (referenced_doc_id, "Referenced document")):
        exists = db.query(Document).filter(
            Document.id == did,
            doc_scope(repository),
        ).first()
        if not exists:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"{label} not found")

    if not _link_exists(
        db,
        document_reference_table,
        document_id=doc_id,
        referenced_document_id=referenced_doc_id,
    ):
        db.execute(
            document_reference_table.insert().values(
                document_id=doc_id,
                referenced_document_id=referenced_doc_id,
            )
        )
        db.commit()
    return {"status": "linked", "document_id": doc_id, "referenced_document_id": referenced_doc_id}


@router.delete("/documents/{doc_id}/references/{referenced_doc_id}")
async def remove_document_reference(
    owner: str,
    repo: str,
    doc_id: str,
    referenced_doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Remove an outgoing reference between two documents (idempotent)."""
    get_repository_or_404(owner, repo, db, current_user)
    db.execute(
        document_reference_table.delete().where(
            and_(
                document_reference_table.c.document_id == doc_id,
                document_reference_table.c.referenced_document_id == referenced_doc_id,
            )
        )
    )
    db.commit()
    return {"status": "unlinked"}


@router.get("/documents/{doc_id}/references", response_model=List[DocumentResponse])
async def list_document_references(
    owner: str,
    repo: str,
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """List documents this document references (outgoing edges)."""
    get_repository_or_404(owner, repo, db, current_user)
    docs = (
        db.query(Document)
        .join(
            document_reference_table,
            Document.id == document_reference_table.c.referenced_document_id,
        )
        .filter(document_reference_table.c.document_id == doc_id)
        .all()
    )
    return [DocumentResponse.model_validate(d) for d in docs]


@router.get("/documents/{doc_id}/backlinks", response_model=List[DocumentResponse])
async def list_document_backlinks(
    owner: str,
    repo: str,
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List documents that reference this document (incoming edges)."""
    get_repository_or_404(owner, repo, db, current_user)
    docs = (
        db.query(Document)
        .join(
            document_reference_table,
            Document.id == document_reference_table.c.document_id,
        )
        .filter(document_reference_table.c.referenced_document_id == doc_id)
        .all()
    )
    return [DocumentResponse.model_validate(d) for d in docs]
