"""Change loop (SpecOps, atlas #609) — close the loop after Impact Analysis.

``propose`` turns a ChangeEvent + its impact into a proposed spec ADDENDUM (markdown) + a summary.
``apply`` (human-gated) appends that addendum as a NEW DocumentRevision and records a Decision that
cites the change (and its source/evidence doc) — so "why did this change?" answers precisely later.

Appending an addendum (not rewriting the spec) is deliberate: it's safe, traceable, and matches the
"reach a conclusion → attach an addendum" mental model.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from ..models.change_event import ChangeEvent
from ..models.decision import Decision
from ..models.document import Document, DocumentRevision
from ..models.user import User
from . import llm, spec_sync
from .impact_analysis import _extract_json

logger = logging.getLogger(__name__)

_PROPOSE_SYSTEM = (
    "You are a product-management editor. Given a change signal, its impact on a spec's requirements, "
    "and the current spec, draft a concise ADDENDUM (markdown) that records what changed, which "
    "requirements it affects, and the recommended spec adjustment — plus a one-sentence summary. "
    "Reply with STRICT JSON and nothing else."
)


def _ws_slug(db: Session, change: ChangeEvent):
    if not change.workspace_id:
        return None
    from ..models.workspace import Workspace
    ws = db.query(Workspace).filter(Workspace.id == change.workspace_id).first()
    return ws.slug if ws else None


def propose(db: Session, change: ChangeEvent) -> dict:
    """Draft a proposed addendum for ``change``; persist onto ``change.proposal``."""
    doc = db.query(Document).filter(Document.id == change.document_id).first()
    if doc is None:
        return {"addendum": None, "summary": None, "error": "spec not found"}

    rev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    spec_text = ((rev.content_text if rev else "") or "")[:8000]
    impact = change.impact or {}
    affected = "\n".join(
        f"- {a.get('target_ref')} ({a.get('severity')}): {a.get('rationale')}"
        for a in (impact.get("affected") or []) if isinstance(a, dict))

    src_note = ""
    if change.source_document_id:
        sd = db.query(Document).filter(Document.id == change.source_document_id).first()
        if sd:
            src_note = f'\nReference/evidence doc: "{sd.title}"'

    user = (
        f"# Spec: {doc.title}\n\n{spec_text}\n\n"
        f"# Change\nTitle: {change.title or ''}\nSource: {change.source or ''}{src_note}\n"
        f"Material:\n{(change.source_material or '')[:4000]}\n\n"
        f"# Impact on requirements\n{affected or '(none computed)'}\n\n"
        'Return JSON exactly: {"addendum":"## Addendum — ...\\n\\n...markdown...","summary":"one sentence"}. '
        "The addendum states what changed, which requirements it affects, and the recommended adjustment. Keep it tight."
    )

    raw = llm.call_llm(_PROPOSE_SYSTEM, user, stage="spec_writer", workspace_slug=_ws_slug(db, change))
    proposal = {"addendum": None, "summary": None}
    if raw:
        try:
            p = json.loads(_extract_json(raw))
            if isinstance(p, dict):
                proposal = {"addendum": (str(p.get("addendum") or "").strip() or None),
                            "summary": p.get("summary")}
        except Exception as e:
            logger.error("change_loop.propose: unparseable LLM result: %s", e)
    change.proposal = proposal
    db.commit()
    return proposal


def apply(db: Session, change: ChangeEvent, user: User) -> dict:
    """Apply the proposed addendum: new spec revision + recorded Decision. Human-gated by the caller."""
    if change.status == "applied":
        return {"status": "applied", "decision_id": str(change.decision_id) if change.decision_id else None}
    proposal = change.proposal or {}
    addendum = (proposal.get("addendum") or "").strip()
    if not addendum:
        return {"error": "no proposal to apply — run propose first"}
    doc = db.query(Document).filter(Document.id == change.document_id).first()
    if doc is None:
        return {"error": "spec not found"}

    rev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    current = ((rev.content_text if rev else "") or "").rstrip()
    new_body = f"{current}\n\n{addendum}\n"
    summary = (proposal.get("summary") or "")[:160]
    spec_sync.sync_spec(db, doc, new_body, editor_id=user.id,
                        summary=f"Applied change {change.ref or ''}: {summary}".strip())

    decision = Decision(
        workspace_id=change.workspace_id,
        source="proposal", source_ref=str(change.id),
        header=change.ref or "Change applied",
        prompt=(change.title or "Spec change"),
        rationale=(proposal.get("summary") or None),
        status="decided", owner_id=user.id, decided_by=user.id,
        decided_at=datetime.now(timezone.utc),
    )
    db.add(decision)
    db.flush()
    change.decision_id = decision.id
    change.status = "applied"
    db.commit()
    return {"status": "applied", "decision_id": str(decision.id)}
