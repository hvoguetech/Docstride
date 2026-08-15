"""Spec dependency edges (SpecOps, atlas #619).

``infer`` uses the LLM to propose edges (AC rests_on assumption, AC depends_on AC) from the spec's
objects and persists new ones. ``at_risk_requirements`` and ``impacted_by`` are the exact relational
queries the edges unlock — the substrate for "which reqs rest on unvalidated assumptions?" and "if we
remove X, what's affected?". Semantic NL retrieval is Semantica's job; these are exact joins.
"""

from __future__ import annotations

import json
import logging

from sqlalchemy.orm import Session

from ..models.assumption import Assumption
from ..models.document import AcceptanceCriterion, Document, SpecQuestion, SpecSection
from ..models.spec_dependency import DEPENDENCY_KINDS, SpecDependency
from . import llm
from .impact_analysis import _extract_json

logger = logging.getLogger(__name__)

_INFER_SYSTEM = (
    "You map dependencies between a spec's objects. Given acceptance criteria, assumptions, and open "
    "questions, list edges: an AC 'rests_on' an assumption (it's only valid if that assumption holds), "
    "an AC 'depends_on' another AC, or an AC 'blocked_by' an open question (the AC can't be finalized "
    "until that question is answered). Only real dependencies; no guessing. Reply with STRICT JSON only."
)


def _ac_catalog(db: Session, doc: Document):
    rows = (db.query(AcceptanceCriterion)
            .join(SpecSection, AcceptanceCriterion.section_id == SpecSection.id)
            .filter(SpecSection.document_id == doc.id).all())
    return {str(a.id): (a.ref or str(a.id), a.description) for a in rows}


def _asm_catalog(db: Session, doc: Document):
    rows = db.query(Assumption).filter(Assumption.document_id == doc.id).all()
    return {str(a.id): (a.ref or str(a.id), a.statement, a.status) for a in rows}


def _q_catalog(db: Session, doc: Document):
    """Open (unresolved) questions only — an answered question no longer blocks anything."""
    rows = (db.query(SpecQuestion)
            .filter(SpecQuestion.document_id == doc.id, SpecQuestion.status == "open").all())
    return {str(q.id): (q.ref or str(q.id), q.question, q.status) for q in rows}


def infer(db: Session, doc: Document, created_by=None) -> list:
    """Infer + persist dependency edges for the spec. Returns the newly created edges."""
    acs = _ac_catalog(db, doc)
    asms = _asm_catalog(db, doc)
    qs = _q_catalog(db, doc)
    if not acs:
        return []

    ac_lines = "\n".join(f"- AC id={i} ref={ref}: {desc}" for i, (ref, desc) in acs.items())
    asm_lines = "\n".join(f"- ASM id={i} ref={ref}: {stmt}" for i, (ref, stmt, _st) in asms.items()) or "(none)"
    q_lines = "\n".join(f"- Q id={i} ref={ref}: {q}" for i, (ref, q, _st) in qs.items()) or "(none)"
    user = (
        f"# Acceptance criteria\n{ac_lines}\n\n# Assumptions\n{asm_lines}\n\n# Open questions\n{q_lines}\n\n"
        'Return JSON: {"edges":[{"from_type":"ac","from_id":"<AC id>",'
        '"to_type":"ac"|"assumption"|"question","to_id":"<id>",'
        '"kind":"rests_on"|"depends_on"|"blocked_by","note":"why (short)"}]}. from must be an AC id '
        "above; to must be an AC, assumption, or open-question id above (use blocked_by for questions). "
        "Only genuine dependencies."
    )
    raw = llm.call_llm(_INFER_SYSTEM, user, stage="spec_writer",
                       workspace_slug=_ws_slug(db, doc))
    edges = []
    if raw:
        try:
            p = json.loads(_extract_json(raw))
            edges = p.get("edges") if isinstance(p, dict) else []
        except Exception as e:
            logger.error("dependencies.infer: unparseable result: %s", e)

    # Existing edges (dedup on from_id/to_id/kind).
    existing = {(e.from_id, e.to_id, e.kind)
                for e in db.query(SpecDependency).filter(SpecDependency.document_id == doc.id).all()}
    created = []
    for e in (edges if isinstance(edges, list) else []):
        if not isinstance(e, dict):
            continue
        fid, tid = str(e.get("from_id") or ""), str(e.get("to_id") or "")
        kind = e.get("kind") if e.get("kind") in DEPENDENCY_KINDS else "depends_on"
        to_type = e.get("to_type") if e.get("to_type") in ("ac", "assumption", "question") else "ac"
        if fid not in acs:
            continue
        if to_type == "ac" and tid not in acs:
            continue
        if to_type == "assumption" and tid not in asms:
            continue
        if to_type == "question":
            if tid not in qs:
                continue
            kind = "blocked_by"          # the only edge kind that makes sense for a question
        if (fid, tid, kind) in existing or fid == tid:
            continue
        existing.add((fid, tid, kind))
        from_ref = acs[fid][0]
        to_ref = acs[tid][0] if to_type == "ac" else (asms[tid][0] if to_type == "assumption" else qs[tid][0])
        row = SpecDependency(
            workspace_id=doc.workspace_id, document_id=doc.id,
            from_type="ac", from_id=fid, from_ref=from_ref,
            to_type=to_type, to_id=tid, to_ref=to_ref,
            kind=kind, note=(str(e.get("note") or "")[:300] or None), created_by=created_by,
        )
        db.add(row)
        created.append(row)
    if created:
        db.commit()
    return created


def at_risk_requirements(db: Session, doc: Document) -> list:
    """ACs that rest on an assumption that is unvalidated / at risk / invalidated."""
    asm_status = {i: st for i, (_ref, _s, st) in _asm_catalog(db, doc).items()}
    bad = {"unvalidated", "at_risk", "invalidated"}
    edges = (db.query(SpecDependency)
             .filter(SpecDependency.document_id == doc.id,
                     SpecDependency.kind == "rests_on",
                     SpecDependency.to_type == "assumption").all())
    out = []
    for e in edges:
        st = asm_status.get(e.to_id)
        if st in bad:
            out.append({"requirement_ref": e.from_ref, "requirement_id": e.from_id,
                        "assumption_ref": e.to_ref, "assumption_id": e.to_id, "assumption_status": st})
    return out


def blocked_requirements(db: Session, doc: Document) -> list:
    """ACs blocked_by an open (unanswered) question — the AC can't be finalized until it's resolved
    (atlas #612). An answered/dismissed question drops out (its edge stops blocking)."""
    qcat = _q_catalog(db, doc)   # open questions only
    edges = (db.query(SpecDependency)
             .filter(SpecDependency.document_id == doc.id,
                     SpecDependency.kind == "blocked_by",
                     SpecDependency.to_type == "question").all())
    out = []
    for e in edges:
        info = qcat.get(e.to_id)
        if info is None:
            continue
        out.append({"requirement_ref": e.from_ref, "requirement_id": e.from_id,
                    "question_ref": e.to_ref, "question_id": e.to_id, "question": info[1]})
    return out


def impacted_by(db: Session, doc: Document, target_type: str, target_id: str) -> list:
    """One-hop dependents: what would be affected if the target changed/were removed."""
    edges = (db.query(SpecDependency)
             .filter(SpecDependency.document_id == doc.id,
                     SpecDependency.to_type == target_type,
                     SpecDependency.to_id == target_id).all())
    return [{"from_type": e.from_type, "from_id": e.from_id, "from_ref": e.from_ref, "kind": e.kind}
            for e in edges]


def _ws_slug(db: Session, doc: Document):
    if not doc.workspace_id:
        return None
    from ..models.workspace import Workspace
    ws = db.query(Workspace).filter(Workspace.id == doc.workspace_id).first()
    return ws.slug if ws else None
