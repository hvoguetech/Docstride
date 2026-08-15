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
from ..models.document import Document, DocumentRevision, SpecSection
from ..models.user import User
from . import doc_rules, llm, spec_sync
from .impact_analysis import _extract_json

logger = logging.getLogger(__name__)

_PROPOSE_SYSTEM = (
    "You are a product-management editor. Given a change signal, its impact, and a spec's current "
    "sections, revise ONLY the sections that must change to reflect it — return each affected section's "
    "FULL revised markdown (keep its exact heading). Preserve everything else; don't invent sections. "
    "Reply with STRICT JSON and nothing else."
)


def _ws_slug(db: Session, change: ChangeEvent):
    if not change.workspace_id:
        return None
    from ..models.workspace import Workspace
    ws = db.query(Workspace).filter(Workspace.id == change.workspace_id).first()
    return ws.slug if ws else None


def propose(db: Session, change: ChangeEvent) -> dict:
    """Propose per-section edits for ``change`` (old→new, spliceable in place); persist onto
    ``change.proposal`` as {edits:[{section_title, old_content, new_content}], summary}."""
    doc = db.query(Document).filter(Document.id == change.document_id).first()
    if doc is None:
        return {"edits": [], "summary": None, "error": "spec not found"}

    rev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    current_md = ((rev.content_text if rev else "") or "")
    sections = (db.query(SpecSection)
                .filter(SpecSection.document_id == doc.id)
                .order_by(SpecSection.position).all())
    section_block = "\n\n".join(
        f"### SECTION: {s.title}\n{(s.content or '')[:1500]}" for s in sections[:60]) or "(no sections)"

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
        f"# Spec: {doc.title}\n\n# Current sections\n{section_block}\n\n"
        f"# Change\nTitle: {change.title or ''}\nSource: {change.source or ''}{src_note}\n"
        f"Material:\n{(change.source_material or '')[:4000]}\n\n"
        f"# Impact on requirements\n{affected or '(none computed)'}\n\n"
        'For EACH section that must change, return its FULL revised markdown (keep the exact "## Heading"). '
        'Only include sections that genuinely change. Return JSON exactly: '
        '{"edits":[{"section_title":"<exact existing section title>","new_content":"## Heading\\n\\n<revised full section markdown>"}],'
        '"summary":"one sentence"}.'
    )

    raw = llm.call_llm(_PROPOSE_SYSTEM, user, stage="spec_writer", workspace_slug=_ws_slug(db, change))
    edits: list[dict] = []
    summary = None
    if raw:
        try:
            p = json.loads(_extract_json(raw))
            if isinstance(p, dict):
                summary = p.get("summary")
                for e in (p.get("edits") or []):
                    if not isinstance(e, dict):
                        continue
                    st = str(e.get("section_title") or "").strip()
                    nc = str(e.get("new_content") or "").strip()
                    if not st or not nc:
                        continue
                    old = doc_rules.extract_section(current_md, st) or ""
                    edits.append({"section_title": st, "old_content": old, "new_content": nc})
        except Exception as e:
            logger.error("change_loop.propose: unparseable LLM result: %s", e)
    proposal = {"edits": edits, "summary": summary}
    change.proposal = proposal
    db.commit()
    return proposal


def apply(db: Session, change: ChangeEvent, user: User) -> dict:
    """Apply the proposed addendum: new spec revision + recorded Decision. Human-gated by the caller."""
    if change.status == "applied":
        return {"status": "applied", "decision_id": str(change.decision_id) if change.decision_id else None}
    proposal = change.proposal or {}
    edits = proposal.get("edits") or []
    addendum = (proposal.get("addendum") or "").strip()   # legacy append-only proposals
    if not edits and not addendum:
        return {"error": "no proposal to apply — run propose first"}
    doc = db.query(Document).filter(Document.id == change.document_id).first()
    if doc is None:
        return {"error": "spec not found"}

    rev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    current = ((rev.content_text if rev else "") or "")
    if edits:
        # In-place: splice each affected section so the spec BODY stays the current truth (SpecOps §8).
        body = current
        for e in edits:
            st = (e.get("section_title") or "").strip()
            nc = (e.get("new_content") or "").strip()
            if st and nc:
                body = doc_rules.splice_section(body, st, nc)
        new_body = body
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
