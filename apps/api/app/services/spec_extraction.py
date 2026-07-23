"""Server-side spec-extraction agent (c6g.7 + PRD→test_case_spec, plan §2/§9).

On document create/revision this reads the doc, classifies its purpose, and drafts:
  * AcceptanceCriterion rows (the contract) — c6g.7
  * TestCaseSpec line items in 'proposed' (the specified checks) — plan §9

Accountability holds (accountability-sits-with-humans): everything the agent emits
is a DRAFT. ACs are created not_met (a human ratifies at approve_spec); test specs
land 'proposed' (a human confirms/rejects). The agent NEVER advances readiness to
agent_ready and NEVER marks anything met.

Determinism guardrail (plan §9.4): every item must cite a verbatim span that
re-verifies as a substring of the document; items that don't are dropped. The LLM
boundary is services.llm.call_llm (monkeypatched in tests)."""

from __future__ import annotations

import json
import logging
import re
from typing import Optional

from ..core.database import SessionLocal
from ..models.document import (
    Document,
    DocumentRevision,
    SpecSection,
    AcceptanceCriterion,
    ACCategory,
    ACStatus,
    next_ac_ref,
)
from ..models.test_case_spec import TestCaseSpec, TEST_CASE_SPEC_CATEGORIES
from ..models.repository import Repository
from ..core.config import settings
from . import prompt_registry, ai_stage_resolver
from .llm import call_llm, is_enabled

# Registry key for the editable system prompt (overridable per repo/workspace in the Prompts UI).
PROMPT_KEY = "spec.extraction"

logger = logging.getLogger(__name__)

_MIN_SPAN_LEN = 12  # shorter spans are too weak to anchor; treat as unverified
_VALID_AC_CATEGORIES = {c.value for c in ACCategory}

_SYSTEM = (
    "You extract a verification plan from a software specification document. "
    "You DRAFT proposals for human review — you never finalize anything. "
    "For every acceptance criterion and every test-case spec you MUST quote a "
    "verbatim span copied exactly from the document as `source_span` (used to "
    "verify you did not fabricate it). If the document is not a spec/PRD, return "
    "empty lists. Respond with ONLY a JSON object, no prose, no code fences."
)

_USER_TEMPLATE = """Document title: {title}

Document content:
\"\"\"
{content}
\"\"\"

Return JSON exactly shaped as:
{{
  "doc_purpose": "prd" | "design" | "other",
  "sections": [
    {{
      "title": "<section title present in the doc, or a concise heading>",
      "acceptance_criteria": [
        {{"description": "<testable criterion>",
          "category": "functional|performance|security|ux",
          "verification_method": "manual" | "automated:<test reference>",
          "source_span": "<verbatim span copied from the document>"}}
      ],
      "test_case_specs": [
        {{"title": "<short check name>",
          "steps": "<given/when/then or step list>",
          "category": "functional|performance|security|ux",
          "verifies": "<the acceptance criterion description this checks>",
          "source_span": "<verbatim span copied from the document>"}}
      ]
    }}
  ]
}}"""


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip().lower()


def _parse_json(raw: str) -> Optional[dict]:
    """Tolerant JSON extraction — strips code fences / surrounding prose."""
    if not raw:
        return None
    s = raw.strip()
    if s.startswith("```"):
        s = re.sub(r"^```[a-zA-Z]*\n?", "", s)
        s = re.sub(r"\n?```$", "", s).strip()
    start, end = s.find("{"), s.rfind("}")
    if start == -1 or end == -1 or end < start:
        return None
    try:
        return json.loads(s[start:end + 1])
    except json.JSONDecodeError:
        logger.warning("spec extraction: model returned unparseable JSON")
        return None


def _span_verified(span: str, normalized_doc: str) -> bool:
    """Evidence anchor: the cited span must be a real substring of the document."""
    if not span or len(span.strip()) < _MIN_SPAN_LEN:
        return False
    return _normalize(span) in normalized_doc


def _coerce_ac_category(value: str) -> ACCategory:
    return ACCategory(value) if value in _VALID_AC_CATEGORIES else ACCategory.functional


def _coerce_spec_category(value: str) -> str:
    return value if value in TEST_CASE_SPEC_CATEGORIES else "functional"


def _valid_verification_method(value: Optional[str]) -> Optional[str]:
    if not value or value == "manual":
        return None  # NULL == manual
    if value.startswith("automated:") and len(value) > len("automated:"):
        return value
    return None


def extract_from_text(
    title: str, content: str, model: Optional[str] = None, api_key: Optional[str] = None,
    system: Optional[str] = None, preamble: str = "",
) -> Optional[dict]:
    """Run the LLM extraction and return the parsed (unverified) structure, or None.
    ``api_key`` is the resolved per-workspace (or env) key. ``system``/``preamble`` come from the
    prompt registry (see run_extraction_for_document); they fall back to the code default here so
    direct callers/tests keep working."""
    if not content or not content.strip():
        return None
    user = _USER_TEMPLATE.format(title=title, content=content)
    if preamble:
        user = f"{preamble}\n\n{user}"
    raw = call_llm(system or _SYSTEM, user, model=model, api_key=api_key)
    if raw is None:
        return None
    return _parse_json(raw)


def _find_or_create_section(db, document: Document, title: str, existing: dict, span: str) -> SpecSection:
    key = (title or "").strip().lower()
    if key in existing:
        return existing[key]
    section = SpecSection(
        document_id=document.id,
        title=(title or "Acceptance Criteria")[:500],
        content=(span or title or "Auto-extracted section"),
        position=len(existing),
        assigned_agent="spec-extraction-agent",
    )
    db.add(section)
    db.flush()
    existing[key] = section
    return section


def persist_extraction(db, document: Document, parsed: dict) -> dict:
    """Create AC + test_case_spec rows from a parsed+unverified extraction.

    Idempotent: skips an AC whose NORMALIZED description already exists anywhere on the
    document — any section (atlas #378) — and a test spec whose (document, title) already
    exists. So re-running (create-time extract + submit-for-review parse + per-revision
    re-extract), or the same criterion under a differently-titled section, does not
    duplicate, and human-confirmed specs are preserved."""
    revision = (
        db.query(DocumentRevision)
        .filter(DocumentRevision.id == document.current_revision_id)
        .first()
    )
    normalized_doc = _normalize(revision.content_text if revision else "")

    existing_sections = {
        s.title.strip().lower(): s
        for s in db.query(SpecSection).filter(SpecSection.document_id == document.id).all()
    }
    existing_spec_titles = {
        t.title.strip().lower()
        for t in db.query(TestCaseSpec).filter(TestCaseSpec.document_id == document.id).all()
    }
    # atlas #378: dedupe ACs per DOCUMENT (across ALL sections) by NORMALIZED description, so a
    # second extraction pass (create-time LLM extract + submit-for-review deterministic parse +
    # per-revision re-extract) or a differently-titled section can't create duplicate criteria.
    existing_ac_by_norm = {
        _normalize(ac.description): ac
        for ac in (
            db.query(AcceptanceCriterion)
            .join(SpecSection, AcceptanceCriterion.section_id == SpecSection.id)
            .filter(SpecSection.document_id == document.id)
            .all()
        )
    }

    acs_created = 0
    specs_created = 0
    dropped = 0

    for sec in parsed.get("sections", []) or []:
        sec_title = sec.get("title") or ""
        section = None  # created lazily once a verified item needs it

        # Map AC description -> created AC (for linking test specs in this section).
        ac_by_desc: dict[str, AcceptanceCriterion] = {}

        for ac in sec.get("acceptance_criteria", []) or []:
            span = ac.get("source_span", "")
            desc = (ac.get("description") or "").strip()
            if not desc or not _span_verified(span, normalized_doc):
                dropped += 1
                continue
            # Dedupe per-DOCUMENT by normalized description (atlas #378) BEFORE creating the
            # section, so a section whose ACs are all duplicates isn't created either.
            norm = _normalize(desc)
            dup = existing_ac_by_norm.get(norm)
            if dup is not None:
                ac_by_desc[desc.lower()] = dup
                continue
            if section is None:
                section = _find_or_create_section(db, document, sec_title, existing_sections, span)
            new_ac = AcceptanceCriterion(
                section_id=section.id,
                ref=next_ac_ref(db, document.id),
                description=desc,
                category=_coerce_ac_category(ac.get("category", "functional")),
                status=ACStatus.not_met,  # agent never marks met
                verification_method=_valid_verification_method(ac.get("verification_method")),
                position=len(ac_by_desc),
            )
            db.add(new_ac)
            db.flush()
            ac_by_desc[desc.lower()] = new_ac
            existing_ac_by_norm[norm] = new_ac
            acs_created += 1

        for spec in sec.get("test_case_specs", []) or []:
            span = spec.get("source_span", "")
            spec_title = (spec.get("title") or "").strip()
            if not spec_title or not _span_verified(span, normalized_doc):
                dropped += 1
                continue
            if spec_title.lower() in existing_spec_titles:
                continue
            if section is None:
                section = _find_or_create_section(db, document, sec_title, existing_sections, span)
            linked_ac = ac_by_desc.get((spec.get("verifies") or "").strip().lower())
            db.add(TestCaseSpec(
                document_id=document.id,
                section_id=section.id,
                repository_id=document.repository_id,
                title=spec_title[:500],
                steps=spec.get("steps"),
                category=_coerce_spec_category(spec.get("category", "functional")),
                source_span=span,
                acceptance_criterion_id=linked_ac.id if linked_ac else None,
                status="proposed",          # human confirms/rejects
                authored_by_type="agent",
            ))
            existing_spec_titles.add(spec_title.lower())
            specs_created += 1

    return {"acs_created": acs_created, "specs_created": specs_created, "dropped": dropped}


def run_extraction_for_document(document_id: str) -> dict:
    """Entry point for the background task: own session, load, extract, persist, commit.

    Never raises into the caller — extraction is best-effort and must not affect the
    request that triggered it. Resolves the per-workspace Anthropic key (BYO → env
    fallback) and self-gates, so a workspace with its own key works even with no env key.
    """
    db = SessionLocal()
    try:
        document = db.query(Document).filter(Document.id == document_id).first()
        if document is None:
            return {"skipped": True, "reason": "document not found"}
        creds = ai_stage_resolver.effective_creds_for_document(db, document, "spec_extraction")
        if not (settings.SPEC_EXTRACTION_ENABLED and creds.api_key):
            return {"skipped": True, "reason": "extraction disabled or no Anthropic key"}
        revision = (
            db.query(DocumentRevision)
            .filter(DocumentRevision.id == document.current_revision_id)
            .first()
        )
        content = revision.content_text if revision else None
        repository = db.query(Repository).filter(Repository.id == document.repository_id).first()
        resolved = prompt_registry.resolve(db, PROMPT_KEY, repository)
        parsed = extract_from_text(
            document.title, content or "", api_key=creds.api_key, model=creds.model,
            system=resolved.system, preamble=resolved.preamble,
        )
        if not parsed:
            return {"skipped": True, "reason": "no extraction"}
        summary = persist_extraction(db, document, parsed)
        db.commit()
        logger.info("spec extraction for %s: %s", document_id, summary)
        return summary
    except Exception:
        db.rollback()
        logger.exception("spec extraction failed for document %s", document_id)
        return {"error": True}
    finally:
        db.close()
