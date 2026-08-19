"""Change Events API (SpecOps, atlas #608).

Capture a signal against a spec, run Impact Analysis, and list a spec's change events + their impact.
Workspace-scoped + member-gated. The impact analysis runs synchronously on create (one LLM call);
re-run via the analyze endpoint. P2 (#609) turns an impact report into a proposed spec revision.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..middleware.auth import get_current_user_or_api_key
from ..models.change_event import ChangeEvent
from ..models.document import Document
from ..models.user import User
from ..services import change_loop, dependencies, impact_analysis, readiness, signal_intake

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
        "external_ref": ce.external_ref,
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


class FlagAmbiguityRequest(BaseModel):
    question: str                        # what's unclear
    requirement_ref: str | None = None   # e.g. "AC-17" the agent found ambiguous


@router.post("/workspaces/{slug}/documents/{doc_id}/flag-ambiguity")
def flag_ambiguity(
    slug: str,
    doc_id: str,
    body: FlagAmbiguityRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """A coding agent flags an ambiguous requirement back to the spec instead of guessing (SpecOps §17).
    Captures it as a `coding-agent`-sourced ChangeEvent + analyzes impact. Agent-callable (API key)."""
    ws, doc = _ws_and_doc(db, slug, doc_id, current_user)
    if not (body.question or "").strip():
        raise HTTPException(status_code=400, detail="question is required")
    ref = (body.requirement_ref or "").strip()
    n = db.query(ChangeEvent).filter(ChangeEvent.document_id == doc.id).count()
    title = f"Ambiguity: {ref}" if ref else "Requirement ambiguity"
    material = (f"Coding agent flagged {ref} as ambiguous.\n\n" if ref else "") + body.question.strip()
    ce = ChangeEvent(
        workspace_id=ws.id, document_id=doc.id, ref=f"CHG-{n + 1}",
        title=title, source="coding-agent", source_material=material,
        status="impact_required", created_by=current_user.id,
    )
    db.add(ce)
    db.commit()
    db.refresh(ce)
    try:
        impact_analysis.analyze(db, ce)
    except Exception:
        logger.exception("impact analysis failed for ambiguity flag %s", ce.id)
    db.refresh(ce)
    return _ser(ce)


@router.get("/workspaces/{slug}/documents/{doc_id}/readiness")
def get_readiness(
    slug: str,
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Spec readiness (atlas #614): live objective signals + the last cached LLM dimension assessment."""
    _ws, doc = _ws_and_doc(db, slug, doc_id, current_user)
    return {"objective": readiness.objective_signals(db, doc),
            "assessment": doc.readiness_assessment}


@router.post("/workspaces/{slug}/documents/{doc_id}/readiness/assess")
def assess_readiness(
    slug: str,
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """(Re)run the LLM dimension assessment for the spec + cache it."""
    _ws, doc = _ws_and_doc(db, slug, doc_id, current_user)
    assessment = readiness.assess(db, doc)
    return {"objective": readiness.objective_signals(db, doc), "assessment": assessment}


@router.get("/workspaces/{slug}/documents/{doc_id}/impact-graph")
def impact_graph(
    slug: str,
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """The spec's structured graph in ONE call (atlas #613): acceptance criteria + assumptions +
    change events (with their impact edges) + change-driven decisions + readiness. This is the feed
    the semantic layer (Semantica) consumes/indexes, and the substrate for exact relational queries
    Semantica can't do. NL 'why does this exist / what changed' questions are answered by Semantica."""
    from ..models.assumption import Assumption
    from ..models.decision import Decision
    from ..models.document import AcceptanceCriterion, SpecQuestion, SpecSection

    _ws, doc = _ws_and_doc(db, slug, doc_id, current_user)

    def _e(v):
        return v.value if hasattr(v, "value") else v

    acs = [{"ref": ac.ref, "description": ac.description, "status": _e(ac.status),
            "category": _e(ac.category), "section": sec_title}
           for ac, sec_title in (db.query(AcceptanceCriterion, SpecSection.title)
                                 .join(SpecSection, AcceptanceCriterion.section_id == SpecSection.id)
                                 .filter(SpecSection.document_id == doc.id).all())]
    asms = [{"id": str(a.id), "ref": a.ref, "statement": a.statement, "status": a.status, "note": a.note}
            for a in (db.query(Assumption).filter(Assumption.document_id == doc.id)
                      .order_by(Assumption.created_at.asc()).all())]
    # Open questions + §15 taxonomy (atlas #612) — the spec's known unknowns, for Semantica to index.
    questions = [{"id": str(q.id), "ref": q.ref, "question": q.question, "answer": q.answer,
                  "status": q.status, "classification": q.classification, "source": q.source}
                 for q in (db.query(SpecQuestion).filter(SpecQuestion.document_id == doc.id)
                           .order_by(SpecQuestion.created_at.asc()).all())]
    changes = (db.query(ChangeEvent).filter(ChangeEvent.document_id == doc.id)
               .order_by(ChangeEvent.created_at.desc()).all())
    change_list = [{"id": str(c.id), "ref": c.ref, "title": c.title, "status": c.status,
                    "source": c.source, "impact": c.impact} for c in changes]
    change_ids = [str(c.id) for c in changes]
    decisions = []
    if change_ids:
        for d in (db.query(Decision)
                  .filter(Decision.source == "proposal", Decision.source_ref.in_(change_ids)).all()):
            decisions.append({"id": str(d.id), "header": d.header, "prompt": d.prompt,
                              "rationale": d.rationale, "status": d.status,
                              "decided_at": d.decided_at.isoformat() if d.decided_at else None})
    from ..models.spec_dependency import SpecDependency
    deps = [{"id": str(e.id), "from_type": e.from_type, "from_id": e.from_id, "from_ref": e.from_ref,
             "to_type": e.to_type, "to_id": e.to_id, "to_ref": e.to_ref, "kind": e.kind, "note": e.note}
            for e in db.query(SpecDependency).filter(SpecDependency.document_id == doc.id).all()]

    # Glossary terms this spec references via [[term]] (atlas #643, part of #642): each with its
    # definition status, so a spec's dependency on a term — and an unverified reference — surfaces where
    # impact is assessed. Only DEFINED terms are included (an undefined [[X]] is a spec cross-link).
    import re as _re
    from ..models.document import DocumentRevision as _Rev
    from ..models.term_definition import TermDefinition as _TD
    from ..services import semantica_ingest as _si
    referenced_terms: list = []
    content = ((db.query(_Rev.content_text).filter(_Rev.id == doc.current_revision_id).scalar() or "")
               if doc.current_revision_id else "")
    seen_lbl, labels = set(), []
    for _m in _re.finditer(r"\[\[\s*([^\]|]+?)\s*(?:\|[^\]]*)?\]\]", content):
        lbl = _m.group(1).strip()
        if lbl and lbl.lower() not in seen_lbl:
            seen_lbl.add(lbl.lower()); labels.append(lbl)
    if labels and _ws is not None:
        defs = {d.term_id: d for d in db.query(_TD).filter(_TD.workspace_id == _ws.id).all()}
        for lbl in labels:
            d = defs.get(_si.term_id_for(str(_ws.id), lbl))
            if d is not None:
                referenced_terms.append({"label": lbl, "status": d.status, "term_id": d.term_id})

    return {
        "document_id": str(doc.id), "title": doc.title,
        "acceptance_criteria": acs, "assumptions": asms,
        "open_questions": questions,
        "change_events": change_list, "decisions": decisions,
        "dependencies": deps,
        "referenced_terms": referenced_terms,
        "at_risk_requirements": dependencies.at_risk_requirements(db, doc),
        "blocked_requirements": dependencies.blocked_requirements(db, doc),
        "readiness": readiness.objective_signals(db, doc),
    }


@router.get("/workspaces/{slug}/documents/{doc_id}/dependencies")
def list_dependencies(
    slug: str, doc_id: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key),
):
    """Dependency edges for the spec + the derived at-risk requirements."""
    from ..models.spec_dependency import SpecDependency
    _ws, doc = _ws_and_doc(db, slug, doc_id, current_user)
    edges = db.query(SpecDependency).filter(SpecDependency.document_id == doc.id).all()
    return {
        "dependencies": [{"id": str(e.id), "from_type": e.from_type, "from_id": e.from_id, "from_ref": e.from_ref,
                          "to_type": e.to_type, "to_id": e.to_id, "to_ref": e.to_ref, "kind": e.kind, "note": e.note}
                         for e in edges],
        "at_risk_requirements": dependencies.at_risk_requirements(db, doc),
        "blocked_requirements": dependencies.blocked_requirements(db, doc),
    }


@router.post("/workspaces/{slug}/documents/{doc_id}/dependencies/infer")
def infer_dependencies(
    slug: str, doc_id: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key),
):
    """LLM-infer + persist dependency edges (AC rests_on assumption / AC depends_on AC)."""
    _ws, doc = _ws_and_doc(db, slug, doc_id, current_user)
    created = dependencies.infer(db, doc, created_by=current_user.id)
    return {"created": len(created),
            "at_risk_requirements": dependencies.at_risk_requirements(db, doc)}


@router.get("/workspaces/{slug}/documents/{doc_id}/impacted-by")
def impacted_by(
    slug: str, doc_id: str, target_type: str, target_id: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key),
):
    """What depends on a given object — "if we remove X, what's affected?" (one hop)."""
    _ws, doc = _ws_and_doc(db, slug, doc_id, current_user)
    return {"impacted": dependencies.impacted_by(db, doc, target_type, target_id)}


# ── Open questions + §15 taxonomy (SpecOps, atlas #612) ─────────────────────────────────────────
# First-class trackable unknowns/forks on a spec. Reuses the shared SpecQuestion model + service; the
# repo-scoped CRUD in documents.py still serves the docs surface. These are the workspace-scoped
# endpoints the Builder "Changes" tab uses (same shape as assumptions/readiness).

def _q_ser(q) -> dict:
    return {
        "id": str(q.id), "ref": q.ref, "question": q.question, "answer": q.answer,
        "status": q.status, "source": q.source,
        "classification": getattr(q, "classification", None) or "unknown",
        "answered_at": q.answered_at.isoformat() if q.answered_at else None,
    }


def _open_questions(db: Session, doc) -> list:
    from ..models.document import SpecQuestion
    rows = (db.query(SpecQuestion)
            .filter(SpecQuestion.document_id == doc.id)
            .order_by(SpecQuestion.status.asc(), SpecQuestion.created_at.asc()).all())
    return [_q_ser(q) for q in rows]


class CreateQuestion(BaseModel):
    question: str
    classification: str | None = None


class UpdateQuestion(BaseModel):
    answer: str | None = None
    status: str | None = None
    classification: str | None = None


@router.get("/workspaces/{slug}/documents/{doc_id}/open-questions")
def list_open_questions(
    slug: str, doc_id: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key),
):
    """The spec's open questions with their §15 classification (open first, then answered)."""
    _ws, doc = _ws_and_doc(db, slug, doc_id, current_user)
    return {"open_questions": _open_questions(db, doc)}


@router.post("/workspaces/{slug}/documents/{doc_id}/open-questions")
def create_open_question(
    slug: str, doc_id: str, body: CreateQuestion,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key),
):
    """Manually raise an open question — a PM (or agent) surfacing an unknown or a fork. Deduped by
    text via ``spec_questions.capture``."""
    from ..models.document import SPEC_QUESTION_CLASSIFICATIONS, SpecQuestion
    from ..services import spec_questions
    _ws, doc = _ws_and_doc(db, slug, doc_id, current_user)
    text = (body.question or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="question is required")
    spec_questions.capture(db, doc, [text], "manual")
    q = (db.query(SpecQuestion)
         .filter(SpecQuestion.document_id == doc.id, SpecQuestion.question == text)
         .order_by(SpecQuestion.created_at.desc()).first())
    if q is not None and body.classification in SPEC_QUESTION_CLASSIFICATIONS:
        q.classification = body.classification
    db.commit()
    if q is not None:
        db.refresh(q)
    return _q_ser(q) if q is not None else {}


@router.post("/workspaces/{slug}/documents/{doc_id}/open-questions/classify")
def classify_open_questions(
    slug: str, doc_id: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key),
):
    """LLM-triage all OPEN questions into the §15 taxonomy in one pass. Returns the updated list."""
    from ..services import spec_questions
    ws, doc = _ws_and_doc(db, slug, doc_id, current_user)
    spec_questions.classify(db, doc, workspace_slug=ws.slug)
    return {"open_questions": _open_questions(db, doc)}


@router.post("/workspaces/{slug}/documents/{doc_id}/open-questions/{qid}")
def update_open_question(
    slug: str, doc_id: str, qid: str, body: UpdateQuestion,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key),
):
    """Update one question: set §15 classification (agent OK), or record an answer / resolve status
    (human only — answering is a scope decision). Answering flips it to ``known``; reopening → ``unknown``."""
    from ..models.document import (SPEC_QUESTION_CLASSIFICATIONS, SPEC_QUESTION_STATUSES,
                                   SpecQuestion)
    _ws, doc = _ws_and_doc(db, slug, doc_id, current_user)
    q = (db.query(SpecQuestion)
         .filter(SpecQuestion.id == qid, SpecQuestion.document_id == doc.id).first())
    if q is None:
        raise HTTPException(status_code=404, detail="question not found")
    is_agent = getattr(current_user, "user_type", None) == "agent"
    if (body.answer is not None or body.status is not None) and is_agent:
        raise HTTPException(status_code=403,
                            detail="Answering or resolving a question is a human decision")
    if body.classification is not None:
        if body.classification not in SPEC_QUESTION_CLASSIFICATIONS:
            raise HTTPException(status_code=422,
                                detail=f"classification must be one of {SPEC_QUESTION_CLASSIFICATIONS}")
        q.classification = body.classification
    if body.answer is not None:
        text = body.answer.strip()
        q.answer = text or None
        q.status = "answered" if text else "open"
        q.classification = "known" if text else "unknown"
        q.answered_by_id = current_user.id if text else None
        q.answered_at = func.now() if text else None
    if body.status is not None:
        if body.status not in SPEC_QUESTION_STATUSES:
            raise HTTPException(status_code=422,
                                detail=f"status must be one of {SPEC_QUESTION_STATUSES}")
        q.status = body.status
        if body.status == "dismissed":
            q.answer = None
            q.answered_by_id = None
            q.answered_at = None
    db.flush(); db.refresh(q)
    # Mirror an answer into the unified decisions surface (best-effort; must not fail the update).
    if q.status == "answered" and q.answer:
        try:
            from ..services import decision_capture
            decision_capture.record_spec_question_decision(db, q, doc)
        except Exception:
            logger.exception("spec-question decision mirror failed for question %s", q.id)
    db.commit(); db.refresh(q)
    return _q_ser(q)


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


@router.get("/workspaces/{slug}/change-events")
def workspace_change_digest(
    slug: str,
    since_hours: int = 168,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Workspace-wide 'what changed' digest (atlas #610) — recent change events across ALL the
    workspace's specs, newest first, each tagged with its spec title + impact."""
    ws = _member_workspace(db, slug, current_user)
    cutoff = datetime.now(timezone.utc) - timedelta(hours=max(1, min(since_hours, 24 * 90)))
    rows = (db.query(ChangeEvent)
            .filter(ChangeEvent.workspace_id == ws.id, ChangeEvent.created_at >= cutoff)
            .order_by(ChangeEvent.created_at.desc()).all())
    doc_ids = {r.document_id for r in rows}
    titles = {}
    if doc_ids:
        titles = {str(d.id): d.title for d in db.query(Document).filter(Document.id.in_(doc_ids)).all()}
    out = []
    for r in rows:
        d = _ser(r)
        d["document_title"] = titles.get(str(r.document_id))
        out.append(d)
    return {"change_events": out, "since_hours": since_hours}


class IngestSignalRequest(BaseModel):
    source_material: str
    source: str | None = None
    source_document_id: str | None = None
    external_ref: str | None = None      # the source's stable id → idempotent re-delivery


@router.post("/workspaces/{slug}/ingest-signal")
def ingest_signal(
    slug: str,
    body: IngestSignalRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Classify an incoming signal to the spec it most affects + capture it as an analyzed ChangeEvent
    (atlas #610). The ingestion primitive connectors/webhooks call (auth via a workspace API key);
    idempotent on (workspace, source, external_ref). Returns matched:false when nothing clearly fits."""
    ws = _member_workspace(db, slug, current_user)
    if not (body.source_material or "").strip():
        raise HTTPException(status_code=400, detail="source_material is required")

    # Idempotency: a re-delivered signal (same source + external_ref) returns the existing event.
    if body.external_ref:
        existing = (db.query(ChangeEvent)
                    .filter(ChangeEvent.workspace_id == ws.id,
                            ChangeEvent.source == (body.source or None),
                            ChangeEvent.external_ref == body.external_ref).first())
        if existing is not None:
            return {"matched": True, "deduped": True,
                    "document_id": str(existing.document_id), "change_event": _ser(existing)}

    doc_id = signal_intake.classify_signal(db, ws, body.source_material, body.source)
    if not doc_id:
        return {"matched": False}
    doc = db.query(Document).filter(Document.id == doc_id, Document.workspace_id == ws.id).first()
    if doc is None:
        return {"matched": False}
    n = db.query(ChangeEvent).filter(ChangeEvent.document_id == doc.id).count()
    title = (body.source_material.strip().splitlines()[0][:120] or "Signal")
    ce = ChangeEvent(
        workspace_id=ws.id, document_id=doc.id, ref=f"CHG-{n + 1}",
        title=title, source=(body.source or None), external_ref=(body.external_ref or None),
        source_material=body.source_material, source_document_id=(body.source_document_id or None),
        status="impact_required", created_by=current_user.id,
    )
    db.add(ce)
    db.commit()
    db.refresh(ce)
    try:
        impact_analysis.analyze(db, ce)
    except Exception:
        logger.exception("impact analysis failed for ingested signal %s", ce.id)
    db.refresh(ce)
    return {"matched": True, "document_id": str(doc.id), "document_title": doc.title, "change_event": _ser(ce)}
