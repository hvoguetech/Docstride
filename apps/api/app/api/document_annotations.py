"""Document annotation API (atlas #540) — highlight a span of a document, and create an issue that
references that highlighted part.

Mounted under the repo-scoped documents prefix (``/repos/{owner}/{repo}/documents``). Every route is
gated by ``settings.DOC_ANNOTATIONS_ENABLED`` — when off the feature is invisible (404), so nothing
changes until it's deliberately enabled. Access reuses the repo gate (``get_repository_or_404``);
annotations are organizational, so agents (API key) may create/list them like other doc links.

The anchor is stored out-of-band (see models.DocumentAnnotation): char offsets into the revision's
content_text + a text-quote (quoted_text + prefix/suffix) for robust re-location. The frontend
renders the highlight as an overlay from these fields.
"""

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.config import settings
from ..core.database import get_db
from ..middleware.auth import get_current_user_or_api_key
from ..models.user import User
from ..models.document import Document, DocumentAnnotation
from ..models.issue import Issue
from ..models.reference import issue_document_table
from .documents import get_repository_or_404

router = APIRouter()


# ── schemas ───────────────────────────────────────────────────────────────────


class AnnotationInput(BaseModel):
    from_pos: int = Field(ge=0)
    to_pos: int = Field(ge=0)
    quoted_text: str = Field(min_length=1, max_length=10000)
    prefix: Optional[str] = Field(default=None, max_length=200)
    suffix: Optional[str] = Field(default=None, max_length=200)


class AnnotationResponse(BaseModel):
    id: str
    document_id: str
    revision_id: Optional[str]
    from_pos: int
    to_pos: int
    quoted_text: str
    prefix: Optional[str]
    suffix: Optional[str]
    status: str
    issue_numbers: List[int] = []


class CreateIssueFromSelection(BaseModel):
    annotation: AnnotationInput
    title: str = Field(min_length=1, max_length=255)
    body: Optional[str] = None
    priority: str = "normal"


class CreateIssueFromSelectionResponse(BaseModel):
    issue_number: int
    annotation_id: str


_PRIORITIES = {"urgent", "high", "normal", "low", "backlog"}


# ── helpers ───────────────────────────────────────────────────────────────────


def _require_enabled():
    if not settings.DOC_ANNOTATIONS_ENABLED:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")


def _get_doc_or_404(db: Session, repository, doc_id: str) -> Document:
    doc = db.query(Document).filter(
        Document.id == doc_id, Document.repository_id == repository.id).first()
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    return doc


def _issue_numbers_for(db: Session, annotation_id: str) -> List[int]:
    rows = db.execute(
        issue_document_table.select()
        .with_only_columns(issue_document_table.c.issue_id)
        .where(issue_document_table.c.annotation_id == annotation_id)
    ).fetchall()
    if not rows:
        return []
    ids = [r.issue_id for r in rows]
    return [n for (n,) in db.query(Issue.number).filter(Issue.id.in_(ids)).all()]


def _serialize(db: Session, ann: DocumentAnnotation) -> AnnotationResponse:
    return AnnotationResponse(
        id=str(ann.id), document_id=str(ann.document_id),
        revision_id=str(ann.revision_id) if ann.revision_id else None,
        from_pos=ann.from_pos, to_pos=ann.to_pos, quoted_text=ann.quoted_text,
        prefix=ann.prefix, suffix=ann.suffix, status=ann.status,
        issue_numbers=_issue_numbers_for(db, ann.id),
    )


def _new_annotation(db: Session, doc: Document, data: AnnotationInput, user: User) -> DocumentAnnotation:
    if data.to_pos < data.from_pos:
        raise HTTPException(status_code=422, detail="to_pos must be >= from_pos")
    ann = DocumentAnnotation(
        document_id=doc.id, workspace_id=doc.workspace_id, revision_id=doc.current_revision_id,
        from_pos=data.from_pos, to_pos=data.to_pos, quoted_text=data.quoted_text,
        prefix=data.prefix, suffix=data.suffix, created_by_id=user.id,
    )
    db.add(ann)
    db.flush()
    return ann


# ── routes ────────────────────────────────────────────────────────────────────


@router.get("/{doc_id}/annotations", response_model=List[AnnotationResponse])
async def list_annotations(
    owner: str, repo: str, doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """List a document's active annotations (highlighted spans)."""
    _require_enabled()
    repository = get_repository_or_404(owner, repo, db, current_user)
    _get_doc_or_404(db, repository, doc_id)
    anns = (
        db.query(DocumentAnnotation)
        .filter(DocumentAnnotation.document_id == doc_id, DocumentAnnotation.status != "resolved")
        .order_by(DocumentAnnotation.from_pos)
        .all()
    )
    return [_serialize(db, a) for a in anns]


@router.post("/{doc_id}/annotations", response_model=AnnotationResponse, status_code=status.HTTP_201_CREATED)
async def create_annotation(
    owner: str, repo: str, doc_id: str, body: AnnotationInput,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Create a standalone highlight (no issue yet) on a document span."""
    _require_enabled()
    repository = get_repository_or_404(owner, repo, db, current_user)
    doc = _get_doc_or_404(db, repository, doc_id)
    ann = _new_annotation(db, doc, body, current_user)
    db.commit()
    db.refresh(ann)
    return _serialize(db, ann)


@router.post("/{doc_id}/annotations/issue", response_model=CreateIssueFromSelectionResponse,
             status_code=status.HTTP_201_CREATED)
async def create_issue_from_selection(
    owner: str, repo: str, doc_id: str, body: CreateIssueFromSelection,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Create an issue from a highlighted selection: anchor the span, create the issue, and link the
    two (issue_documents.annotation_id) in ONE transaction so a half-made link can't orphan."""
    _require_enabled()
    repository = get_repository_or_404(owner, repo, db, current_user)
    doc = _get_doc_or_404(db, repository, doc_id)
    priority = body.priority if body.priority in _PRIORITIES else "normal"

    from ..services.issue_numbering import allocate_issue_number

    ann = _new_annotation(db, doc, body.annotation, current_user)
    number = allocate_issue_number(db, repository.id)
    issue = Issue(
        repository_id=repository.id, number=number, title=body.title[:255],
        body=body.body or None, state="open", type="task", priority=priority,
        author_id=current_user.id,
    )
    db.add(issue)
    db.flush()
    db.execute(issue_document_table.insert().values(
        issue_id=issue.id, document_id=doc.id, annotation_id=ann.id))
    db.commit()
    return CreateIssueFromSelectionResponse(issue_number=number, annotation_id=str(ann.id))


@router.post("/{doc_id}/annotations/{annotation_id}/resolve", response_model=AnnotationResponse)
async def resolve_annotation(
    owner: str, repo: str, doc_id: str, annotation_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Mark an annotation resolved (dismiss the highlight; keeps any issue links)."""
    _require_enabled()
    repository = get_repository_or_404(owner, repo, db, current_user)
    _get_doc_or_404(db, repository, doc_id)
    ann = db.query(DocumentAnnotation).filter(
        DocumentAnnotation.id == annotation_id, DocumentAnnotation.document_id == doc_id).first()
    if not ann:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Annotation not found")
    ann.status = "resolved"
    db.commit()
    db.refresh(ann)
    return _serialize(db, ann)


@router.delete("/{doc_id}/annotations/{annotation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_annotation(
    owner: str, repo: str, doc_id: str, annotation_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Delete an annotation. The issue_documents link SET NULLs (the issue stays; it just loses the
    span anchor)."""
    _require_enabled()
    repository = get_repository_or_404(owner, repo, db, current_user)
    _get_doc_or_404(db, repository, doc_id)
    ann = db.query(DocumentAnnotation).filter(
        DocumentAnnotation.id == annotation_id, DocumentAnnotation.document_id == doc_id).first()
    if ann:
        db.delete(ann)
        db.commit()
    return None
