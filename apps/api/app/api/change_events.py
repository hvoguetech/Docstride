"""Change Events API (SpecOps, atlas #608).

Capture a signal against a spec, run Impact Analysis, and list a spec's change events + their impact.
Workspace-scoped + member-gated. The impact analysis runs synchronously on create (one LLM call);
re-run via the analyze endpoint. P2 (#609) turns an impact report into a proposed spec revision.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..middleware.auth import get_current_user_or_api_key
from ..models.change_event import ChangeEvent
from ..models.document import Document
from ..models.user import User
from ..services import change_loop, impact_analysis

logger = logging.getLogger(__name__)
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


def _ser(ce: ChangeEvent) -> dict:
    return {
        "id": str(ce.id),
        "ref": ce.ref,
        "document_id": str(ce.document_id),
        "title": ce.title,
        "source": ce.source,
        "source_material": ce.source_material,
        "source_document_id": str(ce.source_document_id) if ce.source_document_id else None,
        "status": ce.status,
        "impact": ce.impact,
        "proposal": ce.proposal,
        "decision_id": str(ce.decision_id) if ce.decision_id else None,
        "analyzed_at": ce.analyzed_at.isoformat() if ce.analyzed_at else None,
        "created_at": ce.created_at.isoformat() if ce.created_at else None,
    }


def _change_or_404(db: Session, ce_id: str, user: User) -> ChangeEvent:
    ce = db.query(ChangeEvent).filter(ChangeEvent.id == ce_id).first()
    if ce is None:
        raise HTTPException(status_code=404, detail="Change event not found")
    if ce.workspace_id:
        from ..models.workspace import Workspace
        ws = db.query(Workspace).filter(Workspace.id == ce.workspace_id).first()
        if ws is not None:
            _member_workspace(db, ws.slug, user)   # membership gate
    return ce


class CreateChangeRequest(BaseModel):
    source_material: str                 # the raw signal (pasted text or URL)
    title: str | None = None
    source: str | None = None            # e.g. "Stripe API announcement", "Slack #eng"
    source_document_id: str | None = None  # optional: a workspace doc that IS the source/evidence
    analyze: bool = True                 # run impact analysis synchronously on create


@router.post("/workspaces/{slug}/documents/{doc_id}/change-events")
def create_change_event(
    slug: str,
    doc_id: str,
    body: CreateChangeRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Capture a change signal against a spec + (by default) analyze its impact immediately."""
    ws, doc = _ws_and_doc(db, slug, doc_id, current_user)
    if not (body.source_material or "").strip():
        raise HTTPException(status_code=400, detail="source_material is required")
    n = db.query(ChangeEvent).filter(ChangeEvent.document_id == doc.id).count()
    title = (body.title or "").strip() or (body.source_material.strip().splitlines()[0][:120] or "Change")
    ce = ChangeEvent(
        workspace_id=ws.id, document_id=doc.id, ref=f"CHG-{n + 1}",
        title=title, source=(body.source or None), source_material=body.source_material,
        source_document_id=(body.source_document_id or None),
        status="impact_required", created_by=current_user.id,
    )
    db.add(ce)
    db.commit()
    db.refresh(ce)
    if body.analyze:
        try:
            impact_analysis.analyze(db, ce)
        except Exception:
            logger.exception("impact analysis failed for change %s", ce.id)
        db.refresh(ce)
    return _ser(ce)


@router.get("/workspaces/{slug}/documents/{doc_id}/change-events")
def list_change_events(
    slug: str,
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """List a spec's change events (newest first) with their impact reports."""
    _ws, doc = _ws_and_doc(db, slug, doc_id, current_user)
    rows = (db.query(ChangeEvent)
            .filter(ChangeEvent.document_id == doc.id)
            .order_by(ChangeEvent.created_at.desc()).all())
    return {"change_events": [_ser(r) for r in rows]}


@router.post("/change-events/{ce_id}/analyze")
def reanalyze_change_event(
    ce_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Re-run impact analysis for a change event (e.g. after the spec changed)."""
    ce = db.query(ChangeEvent).filter(ChangeEvent.id == ce_id).first()
    if ce is None:
        raise HTTPException(status_code=404, detail="Change event not found")
    if ce.workspace_id:
        from ..models.workspace import Workspace
        ws = db.query(Workspace).filter(Workspace.id == ce.workspace_id).first()
        if ws is not None:
            _member_workspace(db, ws.slug, current_user)   # membership gate
    impact_analysis.analyze(db, ce)
    db.refresh(ce)
    return _ser(ce)


@router.post("/change-events/{ce_id}/propose")
def propose_change_revision(
    ce_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Draft a proposed spec addendum for this change (from its impact)."""
    ce = _change_or_404(db, ce_id, current_user)
    change_loop.propose(db, ce)
    db.refresh(ce)
    return _ser(ce)


@router.post("/change-events/{ce_id}/apply")
def apply_change(
    ce_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Apply the proposed addendum → new spec revision + recorded decision. Human-only (accountability)."""
    if getattr(current_user, "user_type", None) == "agent":
        raise HTTPException(status_code=403, detail="Only a human can apply a change to the spec")
    ce = _change_or_404(db, ce_id, current_user)
    result = change_loop.apply(db, ce, current_user)
    if result.get("error"):
        raise HTTPException(status_code=400, detail=result["error"])
    db.refresh(ce)
    return _ser(ce)


@router.post("/change-events/{ce_id}/dismiss")
def dismiss_change(
    ce_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Mark a change reviewed with no spec change needed."""
    ce = _change_or_404(db, ce_id, current_user)
    ce.status = "dismissed"
    db.commit()
    db.refresh(ce)
    return _ser(ce)
