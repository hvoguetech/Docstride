"""Tech-Readiness analyzer (spec 2f5421aa, atlas #245) — the third Spec Advisor dimension.

DECISION (see the linked decision record): tech-readiness is an **LLM judgment**, not a
keyword check. Whether an implementation element is defined *sufficiently to build*, and — if
not — whether it's **grounded** in a linked reference doc or in code, cannot be inferred from
keyword presence. So there is NO deterministic per-element verdict:

  * Until the LLM grounding assessment (design ae1c6865) is built + persisted, `tech_findings`
    emits a single honest "Not assessed" finding (no false resolved/gap).
  * The keyword rubric below survives only as a RETRIEVAL HINT — it helps the future LLM pass
    decide what to search for in docs/code; it never becomes a finding status.
"""
from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from ..models.document import Document

# (key, human title, keyword hints). Used ONLY by mention_hints() to target retrieval —
# never as an authoritative verdict.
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
    # Category-aware rubrics are a follow-up; v0 uses one implementation rubric for all specs.
    return _DEFAULT_RUBRIC


def mention_hints(text: str, category_slug: Optional[str] = None) -> dict[str, bool]:
    """RETRIEVAL HINT ONLY (not a verdict): which rubric elements are keyword-mentioned in the
    spec text. Keyword presence cannot judge sufficiency, so this never becomes a finding
    status — it helps the (future) LLM assessment target what to look for in docs/code."""
    haystack = (text or "").lower()
    return {
        key: any(kw in haystack for kw in keywords)
        for key, _title, keywords in _rubric_for(category_slug)
    }


def tech_findings(db: Session, document: Document) -> list[dict]:
    """Tech-readiness findings for the advisor.

    A real verdict (resolved / grounded / missing / ambiguous) requires the LLM grounding
    assessment (design ae1c6865): infer sufficiency and, if lacking, ground the element in a
    linked reference doc or in code. Until that persisted assessment exists we do NOT fake
    per-element verdicts from keyword presence — we surface a single honest "Not assessed"
    finding so the dimension is visible and prompts running the analysis.

    (Future: return findings built from the persisted spec_tech_readiness LLM rows when present.)
    """
    return [{
        "dimension": "tech_readiness",
        "check_key": "tech.__unassessed__",
        "title": "Not assessed",
        "status": "weak",       # advisory nudge — neither a false "ok" nor a false "gap"
        "severity": "info",
        "evidence": None,
        "detail": {"assessed": False},
        "action": {
            "text": "Run the LLM tech-readiness analysis to check implementation completeness "
                    "and ground any missing pieces in a reference doc or code.",
            "action_type": "none",
        },
    }]
