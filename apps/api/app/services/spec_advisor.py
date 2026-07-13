"""Unified Spec Advisor (spec 185f534d, rollout step 1).

Normalize the existing advisory analyses — spec_scoring (quality) + spec_structure
(element coverage) — into ONE list of actionable Findings + a summary, at READ TIME. No new
analysis, no LLM call, no migration: it reads each analysis's latest-revision rows and adapts
them. Tech-readiness plugs in later as a third dimension without changing this contract.
"""
from __future__ import annotations

from typing import Iterable

from sqlalchemy.orm import Session

from ..models.document import Document
from . import spec_scoring, spec_structure, tech_readiness

# Worst-wins ordering for the overall summary status.
_STATUS_RANK = {"ok": 0, "weak": 1, "gap": 2}
_SEVERITY = {"ok": "info", "weak": "minor", "gap": "major"}

# Quality score bands (0-100): >=75 ok, 50-74 weak, <50 gap.
_QUALITY_OK = 75
_QUALITY_WEAK = 50
# Quality attributes whose fix is "adjust acceptance criteria" rather than prose edits.
_AC_ATTRS = {"testability", "ac_coverage"}


def _humanize(key: str) -> str:
    return key.replace("_", " ").strip().capitalize()


def _quality_status(score: int) -> str:
    if score >= _QUALITY_OK:
        return "ok"
    if score >= _QUALITY_WEAK:
        return "weak"
    return "gap"


def _quality_findings(scores: Iterable) -> list[dict]:
    """spec_scoring rows -> Findings. Score band -> status; fix action targets ACs for the
    AC-oriented attributes, otherwise a section edit."""
    out: list[dict] = []
    for s in scores:
        score = int(s.score)
        status = _quality_status(score)
        if status == "ok":
            action = {"text": "", "action_type": "none"}
        else:
            verb = "add_ac" if s.attribute in _AC_ATTRS else "edit_section"
            hint = (s.rationale or "").strip()
            text = f"Improve {_humanize(s.attribute).lower()}" + (f": {hint}" if hint else "")
            action = {"text": text, "action_type": verb}
        out.append({
            "dimension": "quality",
            "check_key": f"quality.{s.attribute}",
            "title": f"{_humanize(s.attribute)} ({score}/100)",
            "status": status,
            "severity": _SEVERITY[status],
            "evidence": s.evidence_span,
            "detail": {"score": score, "rationale": s.rationale},
            "action": action,
        })
    return out


def _structure_findings(checks: Iterable) -> list[dict]:
    """spec_structure rows -> Findings. present/weak/missing -> ok/weak/gap; the suggestion
    (or a generated one) becomes the section-edit action."""
    status_map = {"present": "ok", "weak": "weak", "missing": "gap"}
    out: list[dict] = []
    for c in checks:
        status = status_map.get(c.status, "gap")
        if status == "ok":
            action = {"text": "", "action_type": "none"}
        else:
            text = (c.suggestion or "").strip() or (
                f"{'Add' if status == 'gap' else 'Expand'} the {c.element_title} section")
            action = {"text": text, "action_type": "edit_section"}
        out.append({
            "dimension": "structure",
            "check_key": f"structure.{c.element_key}",
            "title": c.element_title,
            "status": status,
            "severity": _SEVERITY[status],
            "evidence": c.evidence_span,
            "detail": {"raw_status": c.status, "rationale": c.rationale, "category": c.category_slug},
            "action": action,
        })
    return out


def summarize(findings: list[dict]) -> dict:
    """Per-dimension {ok, weak, gap} counts + the worst overall status."""
    by_dim: dict[str, dict[str, int]] = {}
    worst = "ok"
    for f in findings:
        counts = by_dim.setdefault(f["dimension"], {"ok": 0, "weak": 0, "gap": 0})
        counts[f["status"]] = counts.get(f["status"], 0) + 1
        if _STATUS_RANK[f["status"]] > _STATUS_RANK[worst]:
            worst = f["status"]
    return {"overall_status": worst, "total": len(findings), "by_dimension": by_dim}


def build_advisor_report(db: Session, document: Document) -> dict:
    """The unified advisory report for a document's current revision. Empty until the spec
    has been scored / structure-checked. Advisory only."""
    findings = (
        _quality_findings(spec_scoring.latest_scores(db, document.id))
        + _structure_findings(spec_structure.latest_checks(db, document.id))
        + tech_readiness.tech_findings(db, document)  # third dimension (spec 2f5421aa)
    )
    return {"document_id": document.id, "findings": findings, "summary": summarize(findings)}
