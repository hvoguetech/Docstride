"""Advisory spec attribute scoring (docs/spec-attribute-scoring-plan.md).

Scores a spec document revision on a fixed set of quality attributes (0–100 each) with a
one-line rationale and a cited span, via the same LLM boundary as spec_extraction. Results
are ADVISORY: nothing in the readiness lifecycle or close gate reads them.

Mirrors spec_extraction.py: same llm.call_llm seam (monkeypatched in tests), same tolerant
JSON parse + verbatim-span re-verification, same own-session background entry point that
never raises into the request that triggered it.
"""

from __future__ import annotations

import logging
import re
from typing import Optional

from ..core.config import settings
from ..core.database import SessionLocal
from ..models.document import Document, DocumentRevision
from ..models.repository import Repository
from ..models.spec_quality_score import SpecQualityScore, SPEC_QUALITY_ATTRIBUTES
from . import prompt_registry
from . import structured_output
from . import ai_stage_resolver
from .llm import call_llm, is_enabled as _llm_enabled

logger = logging.getLogger(__name__)

PROMPT_KEY = "spec.scoring"
_MIN_SPAN_LEN = 12

_ATTR_GUIDE = {
    "clarity": "Is each requirement unambiguous and precisely worded?",
    "completeness": "Are inputs, outputs, edge cases, and error paths specified?",
    "testability": "Can each requirement be turned into a concrete pass/fail test?",
    "ac_coverage": "Does every stated behaviour have a matching acceptance criterion?",
    "scope_boundedness": "Is in-scope vs out-of-scope explicit (no open-ended scope)?",
    "dependency_explicitness": "Are external events/services/contracts named, not implied?",
}

def _structural_user(title: str, content: str) -> str:
    """The LOCKED part of the user message — attribute set + JSON output contract + the
    document. Never sourced from the registry, so an edited prompt cannot change the shape
    we parse (docs/prompt-registry-plan.md §2)."""
    attrs = "\n".join(f'  - "{a}": {q}' for a, q in _ATTR_GUIDE.items())
    shape = ",\n".join(
        f'    "{a}": {{"score": <0-100>, "rationale": "<one line>", "source_span": "<verbatim span>"}}'
        for a in SPEC_QUALITY_ATTRIBUTES
    )
    return (
        f"Document title: {title}\n\n"
        f"Score these attributes:\n{attrs}\n\n"
        f'Document content:\n"""\n{content}\n"""\n\n'
        f"Return JSON exactly shaped as:\n{{\n{shape}\n}}"
    )


def _compose_user(preamble: str, title: str, content: str) -> str:
    """Editable preamble (from the registry) + the locked structural tail."""
    pre = (preamble or "").strip()
    body = _structural_user(title, content)
    return f"{pre}\n\n{body}" if pre else body


def is_enabled() -> bool:
    """Scoring runs only when its own toggle is on AND the shared spec LLM is enabled."""
    return bool(settings.SPEC_SCORING_ENABLED and _llm_enabled())


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip().lower()


def _parse_json(raw: str) -> Optional[dict]:
    """Tolerant JSON extraction — delegates to the shared parser, keeps the local warning."""
    obj = structured_output.extract_json(raw)
    if obj is None and raw:
        logger.warning("spec scoring: model returned unparseable JSON")
    return obj


def _clamp_score(value) -> Optional[int]:
    try:
        n = int(round(float(value)))
    except (TypeError, ValueError):
        return None
    return max(0, min(100, n))


def _span_verified(span: str, normalized_doc: str) -> bool:
    if not span or len(span.strip()) < _MIN_SPAN_LEN:
        return False
    return _normalize(span) in normalized_doc


def score_from_text(
    title: str, content: str, *,
    system: str, preamble: str = "", model: Optional[str] = None, api_key: Optional[str] = None,
) -> Optional[dict]:
    """Run the LLM scoring with the resolved (editable) system + preamble and the locked
    structural tail; return the parsed (unverified) structure, or None. ``api_key`` is the
    resolved per-workspace (or env) key."""
    if not content or not content.strip():
        return None
    raw = call_llm(system, _compose_user(preamble, title, content), model=model, api_key=api_key,
                   stage="spec-scoring")
    if raw is None:
        return None
    return _parse_json(raw)


def persist_scores(db, document: Document, parsed: dict, resolved=None) -> dict:
    """Upsert one SpecQualityScore per attribute for the document's CURRENT revision.

    Idempotent per (revision, attribute): re-scoring refreshes the row in place. Attributes
    the model omitted or returned non-numerically are skipped (no row), never invented."""
    revision = (
        db.query(DocumentRevision)
        .filter(DocumentRevision.id == document.current_revision_id)
        .first()
    )
    if revision is None:
        return {"skipped": True, "reason": "no current revision"}
    normalized_doc = _normalize(revision.content_text or "")
    model_id = settings.SPEC_EXTRACTION_MODEL
    p_key = resolved.key if resolved else PROMPT_KEY
    p_version = resolved.version if resolved else None
    p_scope = resolved.scope if resolved else None

    written = 0
    for attr in SPEC_QUALITY_ATTRIBUTES:
        item = parsed.get(attr)
        if not isinstance(item, dict):
            continue
        score = _clamp_score(item.get("score"))
        if score is None:
            continue
        span = (item.get("source_span") or "").strip() or None
        verified = _span_verified(span or "", normalized_doc)

        existing = (
            db.query(SpecQualityScore)
            .filter(
                SpecQualityScore.revision_id == revision.id,
                SpecQualityScore.attribute == attr,
            )
            .first()
        )
        if existing is not None:
            existing.score = score
            existing.rationale = item.get("rationale")
            existing.evidence_span = span
            existing.span_verified = verified
            existing.model = model_id
            existing.prompt_key = p_key
            existing.prompt_version = p_version
            existing.prompt_scope = p_scope
        else:
            db.add(SpecQualityScore(
                document_id=document.id,
                revision_id=revision.id,
                repository_id=document.repository_id,
                attribute=attr,
                score=score,
                rationale=item.get("rationale"),
                evidence_span=span,
                span_verified=verified,
                model=model_id,
                prompt_key=p_key,
                prompt_version=p_version,
                prompt_scope=p_scope,
            ))
        written += 1
    db.flush()
    return {"scored": written}


def score_document(db, document: Document, model: Optional[str] = None) -> dict:
    """On-demand path: score the doc's current revision in the caller's session (no commit).

    Returns a summary; caller owns the transaction (the endpoint commits)."""
    revision = (
        db.query(DocumentRevision)
        .filter(DocumentRevision.id == document.current_revision_id)
        .first()
    )
    content = revision.content_text if revision else None
    repository = (
        db.query(Repository).filter(Repository.id == document.repository_id).first()
    )
    # Resolve the workspace's Anthropic key (BYO → env fallback). Self-gates here so both
    # the background trigger and the on-demand endpoint share one enablement check.
    creds = ai_stage_resolver.effective_creds_for_repository(db, repository, "spec_scoring")
    if not (settings.SPEC_SCORING_ENABLED and creds.api_key):
        return {"scored": 0, "reason": "scoring disabled or no Anthropic key"}
    resolved = prompt_registry.resolve(db, PROMPT_KEY, repository)
    parsed = score_from_text(
        document.title, content or "",
        system=resolved.system, preamble=resolved.preamble,
        model=model or creds.model, api_key=creds.api_key,
    )
    if not parsed:
        return {"scored": 0, "reason": "no scoring"}
    return persist_scores(db, document, parsed, resolved)


def latest_scores(db, document_id) -> list[SpecQualityScore]:
    """The current revision's scores for a document (one row per attribute)."""
    document = db.query(Document).filter(Document.id == document_id).first()
    if document is None or document.current_revision_id is None:
        return []
    return (
        db.query(SpecQualityScore)
        .filter(
            SpecQualityScore.document_id == document.id,
            SpecQualityScore.revision_id == document.current_revision_id,
        )
        .order_by(SpecQualityScore.attribute.asc())
        .all()
    )


def run_scoring_for_document(document_id: str) -> dict:
    """Background entry point: own session, load, score, persist, commit. Never raises.

    No env-only gate here — score_document resolves the per-workspace key and self-gates,
    so a workspace with its own key still scores even when the platform env key is unset."""
    db = SessionLocal()
    try:
        document = db.query(Document).filter(Document.id == document_id).first()
        if document is None:
            return {"skipped": True, "reason": "document not found"}
        if (getattr(document, "artifact_kind", None) or "markdown") != "markdown":
            # Typed artifacts (diagram / data model / mockup / drawing) are not specs.
            return {"skipped": True, "reason": "not a spec (artifact_kind=%s)" % document.artifact_kind}
        summary = score_document(db, document)
        db.commit()
        logger.info("spec scoring for %s: %s", document_id, summary)
        return summary
    except Exception:
        db.rollback()
        logger.exception("spec scoring failed for document %s", document_id)
        return {"error": True}
    finally:
        db.close()
