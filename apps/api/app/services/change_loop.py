"""Change loop (SpecOps, atlas #609) — close the loop after Impact Analysis.

``propose`` turns a ChangeEvent + its impact into proposed per-section spec edits + a summary, and
``apply`` (human-gated) splices them into a NEW DocumentRevision and records a Decision that cites the
change (and its source/evidence doc) — so "why did this change?" answers precisely later.

The proposal is drafted by the SHARED refine engine (``spec_refine``), the exact engine ``/refine``
uses — so if a workspace binds ``refine`` to an external agent, the change loop routes through it too
(fail-closed, contract-validated) with no parallel prompt to keep in sync. We then present the refined
body as per-section edits (old→new) for review and splice those in place on apply, so the spec BODY
stays the current truth (SpecOps §8) and what you review is exactly what you apply.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from ..models.change_event import ChangeEvent
from ..models.decision import Decision
from ..models.document import Document, DocumentRevision, SpecSection
from ..models.repository import Repository
from ..models.user import User
from . import doc_rules, spec_refine, spec_sync

logger = logging.getLogger(__name__)


def _ws_slug(db: Session, change: ChangeEvent):
    if not change.workspace_id:
        return None
    from ..models.workspace import Workspace
    ws = db.query(Workspace).filter(Workspace.id == change.workspace_id).first()
    return ws.slug if ws else None


def _change_instruction(db: Session, change: ChangeEvent) -> str:
    """Synthesize a refine instruction from the change signal + its impact report."""
    impact = change.impact or {}
    affected = "\n".join(
        f"- {a.get('target_ref')} ({a.get('severity')}): {a.get('rationale')}"
        for a in (impact.get("affected") or []) if isinstance(a, dict))
    src_note = ""
    if change.source_document_id:
        sd = db.query(Document).filter(Document.id == change.source_document_id).first()
        if sd:
            src_note = f'\nReference/evidence doc: "{sd.title}"'
    lines = [
        "Fold this change into the spec, revising ONLY the sections it affects and preserving "
        "everything else. Do not restructure the document or invent sections.",
        f"Change: {change.title or ''}\nSource: {change.source or ''}{src_note}",
    ]
    if change.source_material:
        lines.append(f"Details:\n{(change.source_material or '')[:4000]}")
    if affected:
        lines.append(f"Impact on requirements (revise these):\n{affected}")
    return "\n\n".join(lines)


def _section_edits(db: Session, doc: Document, current_md: str, revised_md: str) -> list[dict]:
    """Diff the refined body against the current one over the spec's known sections → per-section
    edits {section_title, old_content, new_content} for the human to review (and apply to splice)."""
    sections = (db.query(SpecSection)
                .filter(SpecSection.document_id == doc.id)
                .order_by(SpecSection.position).all())
    edits: list[dict] = []
    for s in sections:
        title = (s.title or "").strip()
        if not title:
            continue
        new = doc_rules.extract_section(revised_md, title)
        if new is None:
            continue  # section not present in the refined body → nothing to splice
        old = doc_rules.extract_section(current_md, title) or ""
        if new.strip() != old.strip():
            edits.append({"section_title": title, "old_content": old, "new_content": new})
    return edits


def propose(db: Session, change: ChangeEvent) -> dict:
    """Draft a proposal for ``change`` via the SHARED refine engine (so an external ``refine`` agent
    backs this too), then persist per-section edits onto ``change.proposal`` as
    {edits:[{section_title, old_content, new_content}], revised_body, summary, source, command}."""
    doc = db.query(Document).filter(Document.id == change.document_id).first()
    if doc is None:
        return {"edits": [], "summary": None, "error": "spec not found"}

    rev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    current_md = ((rev.content_text if rev else "") or "")

    repository = (db.query(Repository).filter(Repository.id == doc.repository_id).first()
                  if doc.repository_id else None)
    try:
        result = spec_refine.refine_body(
            db, doc, repository, instruction=_change_instruction(db, change),
            workspace_id=change.workspace_id, workspace_slug=_ws_slug(db, change))
    except Exception as e:  # transport / contract / not-configured — fail closed, propose nothing
        logger.error("change_loop.propose: refine failed for change %s: %s", change.id, e)
        return {"edits": [], "summary": None, "error": f"could not draft a proposal: {e}"}

    revised_body = result["revised_body"]
    edits = _section_edits(db, doc, current_md, revised_body)
    summary = result.get("summary") or (change.title or "Spec change")
    proposal = {"edits": edits, "revised_body": revised_body, "summary": summary,
                "source": result.get("source"), "command": result.get("command")}
    change.proposal = proposal
    db.commit()
    return proposal


def apply(db: Session, change: ChangeEvent, user: User) -> dict:
    """Apply the proposed addendum: new spec revision + recorded Decision. Human-gated by the caller."""
    if change.status == "applied":
        return {"status": "applied", "decision_id": str(change.decision_id) if change.decision_id else None}
    proposal = change.proposal or {}
    edits = proposal.get("edits") or []
    revised_body = (proposal.get("revised_body") or "").strip()
    addendum = (proposal.get("addendum") or "").strip()   # legacy append-only proposals
    if not edits and not revised_body and not addendum:
        return {"error": "no proposal to apply — run propose first"}
    doc = db.query(Document).filter(Document.id == change.document_id).first()
    if doc is None:
        return {"error": "spec not found"}

    rev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    current = ((rev.content_text if rev else "") or "")
    if edits:
        # In-place: splice each affected section so the spec BODY stays the current truth (SpecOps §8)
        # and what the human reviewed (the per-section diff) is exactly what lands.
        body = current
        for e in edits:
            st = (e.get("section_title") or "").strip()
            nc = (e.get("new_content") or "").strip()
            if st and nc:
                body = doc_rules.splice_section(body, st, nc)
        new_body = body
    elif revised_body:
        # No per-section diff resolved (e.g. refine changed content outside known sections) but the
        # engine produced an authoritative revised body → apply it whole.
        new_body = revised_body
    else:
        new_body = f"{current.rstrip()}\n\n{addendum}\n"   # legacy fallback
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
