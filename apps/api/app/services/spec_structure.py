"""Spec structure analysis — check a spec against the REQUIRED STRUCTURE for its type.

The objective behind the suggestions: a spec of a given type must contain a known set of
structural elements. An LLM maps the spec's prose onto that type's rubric and returns, per
element, present | weak | missing (+ a cited span and a concrete suggestion to close the
gap). Advisory only. Rubrics are code-defined here, keyed by DocumentCategory slug
(per-workspace custom rubrics are a follow-up). Reuses the spec LLM seam, the per-workspace
key resolver, and the prompt registry — exactly like spec_scoring.
"""

from __future__ import annotations

import logging
import re
from typing import Optional

from ..core.config import settings
from ..core.database import SessionLocal
from ..models.document import Document, DocumentRevision
from ..models.repository import Repository
from ..models.spec_structure import SpecStructureCheck, STRUCTURE_STATUSES
from . import prompt_registry, structured_output, ai_stage_resolver
from .llm import call_llm

logger = logging.getLogger(__name__)

PROMPT_KEY = "spec.structure"
_MIN_SPAN_LEN = 12

# Required-structure rubrics per spec type (DocumentCategory slug). Ordered.
# 'backend-dev' is the 13-element backend-development-spec contract.
RUBRICS: dict[str, list[dict]] = {
    "backend-dev": [
        {"key": "goal", "title": "Goal", "hint": "The objective — what this backend work achieves and why."},
        {"key": "scope", "title": "In scope / out of scope", "hint": "Explicit in-scope and out-of-scope boundaries."},
        {"key": "workflow", "title": "Workflow diagram", "hint": "The end-to-end flow (sequence/steps), ideally a diagram."},
        {"key": "state_model", "title": "State model", "hint": "States and transitions for the entities involved."},
        {"key": "functional_requirements", "title": "Functional requirements", "hint": "Concrete behaviors the system must implement."},
        {"key": "data_model", "title": "Data model", "hint": "Tables/entities, fields, types, relationships."},
        {"key": "api_contract", "title": "API contract", "hint": "Endpoints, request/response shapes, status codes."},
        {"key": "permissions", "title": "Permission rules", "hint": "Who may do what; authz rules per action."},
        {"key": "error_handling", "title": "Error handling", "hint": "Failure modes, error responses, edge cases."},
        {"key": "acceptance_criteria", "title": "Acceptance criteria", "hint": "Concrete pass/fail conditions."},
        {"key": "tests_expected", "title": "Tests expected", "hint": "The tests that must exist to verify this."},
        {"key": "files_to_modify", "title": "Existing files/modules to modify", "hint": "The concrete code surfaces to touch."},
        {"key": "do_not_change", "title": "Things not to change", "hint": "Explicit guardrails — what must stay untouched."},
    ],
    # Fallback for any spec type without a specific rubric.
    "default": [
        {"key": "goal", "title": "Goal", "hint": "What this achieves and why."},
        {"key": "scope", "title": "In scope / out of scope", "hint": "Explicit boundaries."},
        {"key": "functional_requirements", "title": "Functional requirements", "hint": "Concrete required behaviors."},
        {"key": "acceptance_criteria", "title": "Acceptance criteria", "hint": "Concrete pass/fail conditions."},
        {"key": "risks", "title": "Risks & open questions", "hint": "Known risks and unresolved questions."},
    ],
}


def get_rubric(category_slug: Optional[str], db=None, repository=None, workspace=None) -> tuple[str, list[dict]]:
    """Resolve (slug_used, rubric) — the per-type required structure — via the document_template
    registry (atlas #372): a DB template (repo → workspace → platform) wins, else the code default
    for the type, else the generic 'default'. Backward compatible — called with just a slug it
    returns the code default. (The module-local RUBRICS above is superseded by the registry's
    CODE_DEFAULT_TEMPLATES; kept only for reference.)"""
    from . import document_template
    return document_template.resolve_sections(db, category_slug, repository, workspace)


def is_enabled() -> bool:
    return bool(settings.SPEC_SCORING_ENABLED and (settings.ANTHROPIC_API_KEY or True))


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip().lower()


def _parse_json(raw: str) -> Optional[dict]:
    """Tolerant JSON extraction — delegates to the shared parser, keeps the local warning."""
    obj = structured_output.extract_json(raw)
    if obj is None and raw:
        logger.warning("spec structure: unparseable JSON")
    return obj


def _structural_user(rubric: list[dict], title: str, content: str) -> str:
    elems = "\n".join(f'  - "{e["key"]}" ({e["title"]}): {e["hint"]}' for e in rubric)
    shape = ",\n".join(
        f'    "{e["key"]}": {{"status": "present|weak|missing", "rationale": "<one line>", '
        f'"source_span": "<verbatim span or empty>", "suggestion": "<concrete edit to add/improve this>"}}'
        for e in rubric
    )
    return (
        f"Spec title: {title}\n\n"
        f"Required structural elements for this spec type:\n{elems}\n\n"
        f'Spec content:\n"""\n{content}\n"""\n\n'
        f"For each element decide status (present if clearly covered, weak if partial/vague, "
        f"missing if absent). Quote a verbatim span as source_span when present/weak; give a "
        f"concrete suggestion to add or strengthen it. Return JSON exactly shaped as:\n{{\n{shape}\n}}"
    )


def analyze_text(rubric, title, content, *, system, preamble="", model=None, api_key=None) -> Optional[dict]:
    if not content or not content.strip():
        return None
    pre = (preamble or "").strip()
    body = _structural_user(rubric, title, content)
    user = f"{pre}\n\n{body}" if pre else body
    raw = call_llm(system, user, model=model, api_key=api_key, stage="spec-structure")
    return _parse_json(raw) if raw is not None else None


def _span_verified(span: str, normalized_doc: str) -> bool:
    return bool(span and len(span.strip()) >= _MIN_SPAN_LEN and _normalize(span) in normalized_doc)


def persist(db, document: Document, rubric, slug, parsed: dict, resolved=None) -> dict:
    revision = (
        db.query(DocumentRevision)
        .filter(DocumentRevision.id == document.current_revision_id)
        .first()
    )
    if revision is None:
        return {"skipped": True, "reason": "no current revision"}
    model_id = settings.SPEC_EXTRACTION_MODEL
    p_key = resolved.key if resolved else PROMPT_KEY
    p_version = resolved.version if resolved else None
    p_scope = resolved.scope if resolved else None

    written = 0
    for pos, e in enumerate(rubric):
        item = parsed.get(e["key"])
        if not isinstance(item, dict):
            continue
        status = item.get("status")
        if status not in STRUCTURE_STATUSES:
            continue
        span = (item.get("source_span") or "").strip() or None
        existing = (
            db.query(SpecStructureCheck)
            .filter(SpecStructureCheck.revision_id == revision.id,
                    SpecStructureCheck.element_key == e["key"])
            .first()
        )
        fields = dict(
            element_title=e["title"], position=pos, status=status,
            rationale=item.get("rationale"), evidence_span=span,
            suggestion=item.get("suggestion"), category_slug=slug, model=model_id,
            prompt_key=p_key, prompt_version=p_version, prompt_scope=p_scope,
        )
        if existing is not None:
            for k, v in fields.items():
                setattr(existing, k, v)
        else:
            db.add(SpecStructureCheck(
                document_id=document.id, revision_id=revision.id,
                repository_id=document.repository_id, element_key=e["key"], **fields,
            ))
        written += 1
    db.flush()
    return {"checked": written, "rubric": slug}


def analyze_document(db, document: Document, model: Optional[str] = None) -> dict:
    revision = (
        db.query(DocumentRevision)
        .filter(DocumentRevision.id == document.current_revision_id)
        .first()
    )
    content = revision.content_text if revision else None
    repository = db.query(Repository).filter(Repository.id == document.repository_id).first()
    creds = ai_stage_resolver.effective_creds_for_repository(db, repository, "spec_structure")
    if not (settings.SPEC_SCORING_ENABLED and creds.api_key):
        return {"checked": 0, "reason": "disabled or no Anthropic key"}
    slug = document.category.slug if getattr(document, "category", None) else None
    slug_used, rubric = get_rubric(slug, db=db, repository=repository)
    resolved = prompt_registry.resolve(db, PROMPT_KEY, repository)
    parsed = analyze_text(rubric, document.title, content or "",
                          system=resolved.system, preamble=resolved.preamble,
                          model=model or creds.model, api_key=creds.api_key)
    if not parsed:
        return {"checked": 0, "reason": "no analysis"}
    return persist(db, document, rubric, slug_used, parsed, resolved)


def latest_checks(db, document_id) -> list[SpecStructureCheck]:
    document = db.query(Document).filter(Document.id == document_id).first()
    if document is None or document.current_revision_id is None:
        return []
    return (
        db.query(SpecStructureCheck)
        .filter(SpecStructureCheck.document_id == document.id,
                SpecStructureCheck.revision_id == document.current_revision_id)
        .order_by(SpecStructureCheck.position.asc())
        .all()
    )


def run_for_document(document_id: str) -> dict:
    """Background entry point: own session, analyze, commit. Never raises."""
    db = SessionLocal()
    try:
        document = db.query(Document).filter(Document.id == document_id).first()
        if document is None:
            return {"skipped": True, "reason": "document not found"}
        if (getattr(document, "artifact_kind", None) or "markdown") != "markdown":
            # Typed artifacts (diagram / data model / mockup / drawing) are not specs.
            return {"skipped": True, "reason": "not a spec (artifact_kind=%s)" % document.artifact_kind}
        summary = analyze_document(db, document)
        db.commit()
        return summary
    except Exception:
        db.rollback()
        logger.exception("spec structure analysis failed for %s", document_id)
        return {"error": True}
    finally:
        db.close()
