"""Tech-Readiness analyzer (spec 2f5421aa, atlas #245) — the third Spec Advisor dimension.

v0: deterministic + keyless. Against a rubric of required implementation elements (data model,
state machine, API/service contract, dependencies, error handling, NFRs), check whether the
spec's text mentions each element. A missing element becomes a `gap` Finding whose action is to
define it in-spec OR GROUND it by linking a reference doc/code (the tech-readiness signature).

The richer LLM pass — grounded-by-reference detection, an `ambiguous` status, suggested
sources, and the questions ledger — is a follow-up increment (this establishes the dimension
in the unified advisor and works with no Anthropic key). Advisory only; never gates.
"""
from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from ..models.document import Document, DocumentRevision, SpecSection

# (key, human title, keyword hints) — presence of ANY hint in the spec text = resolved.
_DEFAULT_RUBRIC: list[tuple[str, str, tuple[str, ...]]] = [
    ("data_model", "Data model / entities",
     ("data model", "entity", "entities", "schema", "table", "field")),
    ("state_machine", "State machine / lifecycle",
     ("state machine", "transition", "lifecycle", "status flow", "states")),
    ("api_contract", "API / service contract",
     ("api", "endpoint", "request", "response", "contract", "payload", "params")),
    ("dependencies", "Dependencies / integration points",
     ("depend", "integration", "external service", "upstream", "downstream", "third-party")),
    ("error_handling", "Error handling / failure modes",
     ("error", "failure", "exception", "retry", "fallback", "edge case", "timeout")),
    ("nfr", "Non-functional requirements",
     ("performance", "latency", "security", "scal", "throughput", "sla", "rate limit")),
]


def _rubric_for(category_slug: Optional[str]) -> list:
    # Category-aware rubrics are a follow-up; v0 applies one implementation rubric to all specs.
    return _DEFAULT_RUBRIC


def analyze_text(text: str, category_slug: Optional[str] = None) -> list[dict]:
    """Pure: emit one tech_readiness Finding per rubric element — resolved (ok) if any keyword
    hint appears in the spec text, else missing (gap) with a link/define action."""
    haystack = (text or "").lower()
    out: list[dict] = []
    for key, title, keywords in _rubric_for(category_slug):
        resolved = any(kw in haystack for kw in keywords)
        if resolved:
            out.append({
                "dimension": "tech_readiness", "check_key": f"tech.{key}", "title": title,
                "status": "ok", "severity": "info", "evidence": None,
                "detail": {"resolved": True}, "action": {"text": "", "action_type": "none"},
            })
        else:
            out.append({
                "dimension": "tech_readiness", "check_key": f"tech.{key}", "title": title,
                "status": "gap", "severity": "major", "evidence": None,
                "detail": {"resolved": False},
                "action": {
                    "text": f"Define {title.lower()} in the spec, or link a reference/code that defines it.",
                    "action_type": "link_doc",
                },
            })
    return out


def tech_findings(db: Session, document: Document) -> list[dict]:
    """Assess a document's current-revision body (+ section titles) against the rubric.
    Returns [] for an empty spec so it doesn't flag everything missing on a blank doc."""
    revision = (
        db.query(DocumentRevision)
        .filter(DocumentRevision.id == document.current_revision_id)
        .first()
    )
    content = (revision.content_text if revision else "") or ""
    section_titles = " ".join(
        s.title or "" for s in db.query(SpecSection).filter(SpecSection.document_id == document.id).all()
    )
    if not content.strip() and not section_titles.strip():
        return []
    category = getattr(document, "category", None)
    slug = getattr(category, "slug", None) if category is not None else None
    return analyze_text(f"{section_titles}\n{content}", slug)
