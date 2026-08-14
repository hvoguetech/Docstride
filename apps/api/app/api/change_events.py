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
from ..services import impact_analysis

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
        "status": ce.status,
        "impact": ce.impact,
        "analyzed_at": ce.analyzed_at.isoformat() if ce.analyzed_at else None,
        "created_at": ce.created_at.isoformat() if ce.created_at else None,
    }


class CreateChangeRequest(BaseModel):
    source_material: str                 # the raw signal (pasted text or URL)
    title: str | None = None
    source: str | None = None            # e.g. "Stripe API announcement", "Slack #eng"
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
