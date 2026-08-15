"""Spec readiness (SpecOps, atlas #614).

Two layers:
  * ``objective_signals`` — computed from real data (AC coverage, assumptions breakdown, open change
    events). Trustworthy, cheap, always shown.
  * ``assess`` — an LLM scores qualitative dimensions (business requirements / user flows / edge cases
    / engineering questions / security / analytics), each 0-100 + a note. Signals, not objective truth
    (§16); cached on ``document.readiness_assessment`` so views don't re-run the model.

Answers: "is this spec specified enough for a coding agent to start?"
"""

from __future__ import annotations

import json
import logging

from sqlalchemy.orm import Session

from ..models.document import AcceptanceCriterion, ACStatus, Document, DocumentRevision, SpecSection
from . import llm
from .impact_analysis import _extract_json

logger = logging.getLogger(__name__)

DIMENSIONS = [
    "business_requirements", "user_flows", "edge_cases",
    "engineering_questions", "security_review", "analytics_instrumentation",
]

_ASSESS_SYSTEM = (
    "You assess whether a product spec is specified enough for a coding agent to start. Score each "
    "dimension 0-100 (a signal, not objective truth) with a one-line note. Reply with STRICT JSON only."
)


def objective_signals(db: Session, doc: Document) -> dict:
    from ..models.assumption import Assumption
    from ..models.change_event import ChangeEvent
    from ..models.document import SpecQuestion

    ac_rows = (db.query(AcceptanceCriterion.status)
               .join(SpecSection, AcceptanceCriterion.section_id == SpecSection.id)
               .filter(SpecSection.document_id == doc.id).all())
    ac_total = len(ac_rows)
    ac_met = sum(1 for (st,) in ac_rows if st in (ACStatus.met, ACStatus.waived))

    a_counts = {"total": 0, "unvalidated": 0, "validated": 0, "at_risk": 0, "invalidated": 0}
    for (st,) in db.query(Assumption.status).filter(Assumption.document_id == doc.id).all():
        a_counts["total"] += 1
        if st in a_counts:
            a_counts[st] += 1

    # Open questions by §15 taxonomy (atlas #612) — a spec riddled with unknowns / undecided forks
    # isn't ready. needs_decision is a hard blocker (a fork nobody has chosen).
    q_counts = {"total": 0, "unknown": 0, "needs_decision": 0, "inferred": 0, "known": 0}
    for (cls,) in (db.query(SpecQuestion.classification)
                   .filter(SpecQuestion.document_id == doc.id,
                           SpecQuestion.status == "open").all()):
        q_counts["total"] += 1
        if cls in q_counts:
            q_counts[cls] += 1

    open_changes = (db.query(ChangeEvent)
                    .filter(ChangeEvent.document_id == doc.id,
                            ChangeEvent.status == "impact_required").count())

    return {
        "ac": {"met": ac_met, "total": ac_total,
               "pct": round(100 * ac_met / ac_total) if ac_total else None},
        "assumptions": a_counts,
        "open_questions": q_counts,
        "open_changes": open_changes,
        # Load-bearing risks: assumptions shown false / at risk + undecided forks block "ready".
        "blockers": a_counts["invalidated"] + a_counts["at_risk"] + q_counts["needs_decision"],
    }


def _ws_slug(db: Session, doc: Document):
    if not doc.workspace_id:
        return None
    from ..models.workspace import Workspace
    ws = db.query(Workspace).filter(Workspace.id == doc.workspace_id).first()
    return ws.slug if ws else None


def assess(db: Session, doc: Document) -> dict:
    """Run the LLM dimension assessment + persist onto ``doc.readiness_assessment``."""
    rev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    spec_text = ((rev.content_text if rev else "") or "")[:12000]
    user = (
        f"# Spec: {doc.title}\n\n{spec_text}\n\n"
        f"Score these dimensions 0-100 with a one-line note each: {', '.join(DIMENSIONS)}. "
        'Return JSON exactly: {"dimensions":{"business_requirements":{"score":0-100,"note":"..."},…for each},'
        '"summary":"one sentence on readiness for a coding agent"}.'
    )
    raw = llm.call_llm(_ASSESS_SYSTEM, user, stage="spec_writer", workspace_slug=_ws_slug(db, doc))
    dims: dict = {}
    summary = None
    if raw:
        try:
            p = json.loads(_extract_json(raw))
            if isinstance(p, dict):
                summary = p.get("summary")
                for k, v in (p.get("dimensions") or {}).items():
                    if k in DIMENSIONS and isinstance(v, dict):
                        try:
                            score = max(0, min(100, int(v.get("score"))))
                        except Exception:
                            score = None
                        dims[k] = {"score": score, "note": str(v.get("note") or "")[:200]}
        except Exception as e:
            logger.error("readiness.assess: unparseable LLM result: %s", e)
    assessment = {"dimensions": dims, "summary": summary}
    doc.readiness_assessment = assessment
    db.commit()
    return assessment
