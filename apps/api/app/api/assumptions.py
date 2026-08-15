"""Assumptions API (SpecOps, atlas #611) — first-class product assumptions on a spec + validation.

List/create assumptions on a spec and update their validation status (unvalidated → validated /
at_risk / invalidated) with a note + optional evidence doc. Workspace-scoped, member-gated.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..middleware.auth import get_current_user_or_api_key
from ..models.assumption import ASSUMPTION_STATUSES, Assumption
from ..models.document import Document
from ..models.user import User

router = APIRouter()


def _member_workspace(db: Session, slug: str, user: User):
    from ..models.workspace import Workspace
    from ..rbac.enforcer import get_user_roles
    ws = db.query(Workspace).filter(Workspace.slug == slug).first()
    if ws is None:
        raise HTTPException(status_code=404, detail="Workspace not found")
    if ws.owner_id != user.id and not get_user_roles(user.username, ws.slug):
        raise HTTPException(status_code=403, detail="Not a member of this workspace")
    return ws


def _ws_and_doc(db: Session, slug: str, doc_id: str, user: User):
    ws = _member_workspace(db, slug, user)
    doc = db.query(Document).filter(Document.id == doc_id, Document.workspace_id == ws.id).first()
    if doc is None:
        raise HTTPException(status_code=404, detail="Spec not found in this workspace")
    return ws, doc


def _ser(a: Assumption) -> dict:
    return {
        "id": str(a.id), "ref": a.ref, "document_id": str(a.document_id),
        "statement": a.statement, "status": a.status, "note": a.note,
        "evidence_document_id": str(a.evidence_document_id) if a.evidence_document_id else None,
        "created_at": a.created_at.isoformat() if a.created_at else None,
    }


class CreateAssumption(BaseModel):
    statement: str
    status: str | None = None
    note: str | None = None
    evidence_document_id: str | None = None


class UpdateAssumption(BaseModel):
    statement: str | None = None
    status: str | None = None
    note: str | None = None
    evidence_document_id: str | None = None


@router.get("/workspaces/{slug}/documents/{doc_id}/assumptions")
def list_assumptions(
    slug: str, doc_id: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key),
):
    _ws, doc = _ws_and_doc(db, slug, doc_id, current_user)
    rows = (db.query(Assumption).filter(Assumption.document_id == doc.id)
            .order_by(Assumption.created_at.asc()).all())
    return {"assumptions": [_ser(a) for a in rows]}


@router.post("/workspaces/{slug}/documents/{doc_id}/assumptions")
def create_assumption(
    slug: str, doc_id: str, body: CreateAssumption,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key),
):
    ws, doc = _ws_and_doc(db, slug, doc_id, current_user)
    if not (body.statement or "").strip():
        raise HTTPException(status_code=400, detail="statement is required")
    status = body.status if body.status in ASSUMPTION_STATUSES else "unvalidated"
    n = db.query(Assumption).filter(Assumption.document_id == doc.id).count()
    a = Assumption(
        workspace_id=ws.id, document_id=doc.id, ref=f"ASM-{n + 1}",
        statement=body.statement.strip(), status=status, note=(body.note or None),
        evidence_document_id=(body.evidence_document_id or None), created_by=current_user.id,
    )
    db.add(a)
    db.commit()
    db.refresh(a)
    return _ser(a)


@router.patch("/assumptions/{assumption_id}")
def update_assumption(
    assumption_id: str, body: UpdateAssumption,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key),
):
    a = db.query(Assumption).filter(Assumption.id == assumption_id).first()
    if a is None:
        raise HTTPException(status_code=404, detail="Assumption not found")
    if a.workspace_id:
        from ..models.workspace import Workspace
        ws = db.query(Workspace).filter(Workspace.id == a.workspace_id).first()
        if ws is not None:
            _member_workspace(db, ws.slug, current_user)
    if body.statement is not None:
        a.statement = body.statement.strip() or a.statement
    if body.status is not None:
        if body.status not in ASSUMPTION_STATUSES:
            raise HTTPException(status_code=422, detail=f"status must be one of {ASSUMPTION_STATUSES}")
        a.status = body.status
    if body.note is not None:
        a.note = body.note or None
    if body.evidence_document_id is not None:
        a.evidence_document_id = body.evidence_document_id or None
    db.commit()
    db.refresh(a)
    return _ser(a)
