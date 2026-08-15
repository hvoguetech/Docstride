"""Impact Analysis (SpecOps, atlas #608).

Given a :class:`ChangeEvent` + its spec, compute which of the spec's objects — acceptance criteria
and sections — the change affects, each with a severity and a one-line rationale. One-shot LLM call
over the spec's current revision + its AC/section catalog; the result is persisted onto
``ChangeEvent.impact`` so the PM reviews an impact graph instead of rereading the PRD.

P1 scoped to ACs + sections (both cleanly document-linked). Decisions/assumptions/evidence join the
graph in later phases (#609/#611).
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from ..models.change_event import ChangeEvent
from ..models.document import AcceptanceCriterion, Document, DocumentRevision, SpecSection
from . import llm

logger = logging.getLogger(__name__)

_SYSTEM = (
    "You are a product-management impact analyst. Given a NEW change signal and an existing product "
    "spec (its sections + acceptance criteria), identify ONLY the spec objects the change genuinely "
    "affects, each with a severity (high/medium/low) and a one-sentence rationale. Reply with STRICT "
    "JSON and nothing else."
)


def _extract_json(s: str) -> str:
    s = (s or "").strip()
    a, b = s.find("{"), s.rfind("}")
    return s[a:b + 1] if a != -1 and b > a else s


def _normalize(affected) -> list:
    """Validate/clamp the model's affected list into the stored shape."""
    out = []
    for a in (affected if isinstance(affected, list) else []):
        if not isinstance(a, dict):
            continue
        sev = str(a.get("severity", "")).lower()
        if sev not in ("high", "medium", "low"):
            sev = "medium"
        out.append({
            "target_type": a.get("target_type") if a.get("target_type") in ("ac", "section", "assumption") else "ac",
            "target_id": str(a.get("target_id") or ""),
            "target_ref": str(a.get("target_ref") or ""),
            "severity": sev,
            "rationale": str(a.get("rationale") or "")[:500],
        })
    return out


def _targets(db: Session, doc: Document):
    sections = (db.query(SpecSection)
                .filter(SpecSection.document_id == doc.id)
                .order_by(SpecSection.position).all())
    ac_rows = (db.query(AcceptanceCriterion, SpecSection.title)
               .join(SpecSection, AcceptanceCriterion.section_id == SpecSection.id)
               .filter(SpecSection.document_id == doc.id).all())
    return sections, ac_rows


def analyze(db: Session, change: ChangeEvent) -> dict:
    """Analyze ``change`` against its spec; persist + return the impact report."""
    doc = db.query(Document).filter(Document.id == change.document_id).first()
    if doc is None:
        return {"affected": [], "summary": None, "analyzed": False, "error": "spec not found"}

    rev = (db.query(DocumentRevision)
           .filter(DocumentRevision.id == doc.current_revision_id).first())
    spec_text = ((rev.content_text if rev else "") or "")[:12000]
    sections, ac_rows = _targets(db, doc)

    section_lines = [f"- SECTION [{s.id}] {s.title}" for s in sections[:200]]
    ac_lines = [f"- {ac.ref or ac.id} [{ac.id}] ({sec_title}): {ac.description}"
                for ac, sec_title in ac_rows[:400]]

    from ..models.assumption import Assumption
    asms = db.query(Assumption).filter(Assumption.document_id == doc.id).all()
    asm_lines = [f"- {a.ref or a.id} [{a.id}] ({a.status}): {a.statement}" for a in asms[:200]]

    user = (
        f"# Spec: {doc.title}\n\n{spec_text}\n\n"
        f"# Sections\n" + ("\n".join(section_lines) or "(none)") + "\n\n"
        f"# Acceptance criteria\n" + ("\n".join(ac_lines) or "(none)") + "\n\n"
        f"# Assumptions\n" + ("\n".join(asm_lines) or "(none)") + "\n\n"
        f"# NEW CHANGE SIGNAL\n"
        f"Title: {change.title or ''}\nSource: {change.source or ''}\n"
        f"Material:\n{(change.source_material or '')[:6000]}\n\n"
        'Return JSON exactly like: {"affected":[{"target_type":"ac"|"section"|"assumption","target_id":"<the id in '
        'brackets above>","target_ref":"<AC-n or section title>","severity":"high"|"medium"|"low",'
        '"rationale":"one sentence"}],"summary":"one-sentence overall impact"}. Only include objects '
        "genuinely affected; if none, use an empty affected list."
    )

    ws_slug = None
    if change.workspace_id:
        from ..models.workspace import Workspace
        ws = db.query(Workspace).filter(Workspace.id == change.workspace_id).first()
        ws_slug = ws.slug if ws else None

    raw = llm.call_llm(_SYSTEM, user, stage="spec_writer", workspace_slug=ws_slug)

    affected, summary = [], None
    if raw:
        try:
            parsed = json.loads(_extract_json(raw))
            affected = parsed.get("affected") if isinstance(parsed, dict) else []
            summary = parsed.get("summary") if isinstance(parsed, dict) else None
        except Exception as e:
            logger.error("impact_analysis: unparseable LLM result: %s", e)

    report = {"affected": _normalize(affected), "summary": summary, "analyzed": bool(raw)}
    change.impact = report
    if raw:
        change.status = "analyzed"
    change.analyzed_at = datetime.now(timezone.utc)
    db.commit()
    return report
