"""Shared spec-refine engine (atlas).

ONE place that turns an INSTRUCTION into a revised full spec body, honoring the ``refine`` capability
override: when a repo/workspace binds ``/refine`` to an external agent, we dispatch to it (fail-closed,
contract-validated) instead of the in-app spec_writer LLM. Both the ``/refine`` endpoint AND the
SpecOps change loop (``change_loop.propose``) call this — so an external refiner backs *both* surfaces
with no parallel prompt to keep in sync. (docs/command-overrides-increment-1.md)
"""

from __future__ import annotations

import logging
import re as _re
from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..models.document import Document, DocumentRevision
from ..models.repository import Repository
from . import (ai_stage_resolver, capability_contract, capability_override,
               command_dispatch, document_template, spec_body_parse)
from .llm import call_llm
from .spec_writer import (_missing_sections, _reference_context, _repair_structure,
                          _structure_clause)

logger = logging.getLogger(__name__)


class RefineNotConfigured(RuntimeError):
    """The built-in writer has no API key for this workspace (caller → HTTP 400)."""


class RefineEmpty(RuntimeError):
    """The writer returned no content (caller → HTTP 502)."""


def stage_draft_revision(db: Session, document: Document, body: str, *, editor_id,
                         summary: str = "Edited via chat") -> DocumentRevision:
    """Stage ``body`` as the document's single working DRAFT revision (draft/publish workflow).

    Overwrites the one open draft row in place when present, else creates it and points
    ``document.draft_revision_id`` at it — WITHOUT touching the live/current version, the KB, or the
    agents (publish is when those catch up). Mirrors the documents API's draft branch so a chat-staged
    edit and an editor-staged edit produce an identical draft. The caller commits."""
    content_json = {"type": "doc", "format": "markdown", "source": body}
    draft = (db.query(DocumentRevision)
             .filter(DocumentRevision.id == document.draft_revision_id).first()
             if document.draft_revision_id else None)
    if draft is not None:
        draft.title = document.title
        draft.content_json = content_json
        draft.content_html = ""
        draft.content_text = body
        draft.summary = summary
        draft.editor_id = editor_id
    else:
        max_rev = (db.query(func.max(DocumentRevision.revision_number))
                   .filter(DocumentRevision.document_id == document.id).scalar() or 0)
        draft = DocumentRevision(
            document_id=document.id, revision_number=max_rev + 1, editor_id=editor_id,
            title=document.title, content_json=content_json, content_html="",
            content_text=body, summary=summary)
        db.add(draft)
        db.flush()
        document.draft_revision_id = draft.id
    return draft


def _strip_fence(text: Optional[str]) -> str:
    text = (text or "").strip()
    if text.startswith("```"):
        text = _re.sub(r"^```[a-zA-Z]*\n?", "", text)
        text = _re.sub(r"\n?```$", "", text).strip()
    return text


def _build_prompt(title: str, instruction: str, qa, content: str) -> str:
    """The built-in writer's user prompt — mirrors the /refine endpoint's wording so the in-app
    result is identical whether it's reached from the composer or the change loop."""
    parts = [f'Refine the product specification titled "{title}".']
    if instruction:
        parts.append(f"Apply this requested change: {instruction}")
    if qa:
        qa_block = "\n".join(f"- Q: {a['question']}\n  A: {a['answer']}" for a in qa)
        parts.append("Incorporate the answers to its clarifying questions (resolve each in the "
                     "relevant sections; remove them from 'Open questions'; keep any unanswered):\n"
                     + qa_block)
    parts.append("PRESERVE every existing stable identifier EXACTLY (G-N, NG-N, FR-N, NFR-N, AC-N) — "
                 "do NOT renumber or reorder existing items; give any newly-added item the next "
                 "unused number in its section; keep each acceptance criterion's '(verifies FR-N)' "
                 "reference consistent. This keeps requirements trackable across revisions.")
    parts.append(f'Current spec:\n"""\n{content}\n"""')
    return "\n\n".join(parts)


def _skills_guidance(db: Session, workspace_id, slugs) -> str:
    """Render chat-SELECTED workspace skills as a system-prompt guidance block (atlas #634 P2). Refine
    is a direct LLM call (no VM ~/.claude/skills), so selected skills are injected inline. Only the
    explicitly picked slugs — never all active skills — to avoid bloating every refine prompt."""
    slugs = [s for s in (slugs or []) if s]
    if not workspace_id or not slugs:
        return ""
    try:
        from ..models.skill import Skill
        rows = (db.query(Skill).filter(Skill.workspace_id == workspace_id,
                                       Skill.is_active.is_(True), Skill.slug.in_(slugs)).all())
    except Exception:
        return ""
    blocks = [f"### {r.name}\n{(r.description or '').strip()}\n\n{(r.body or '').strip()}".strip()
              for r in rows]
    if not blocks:
        return ""
    return ("Apply these skills (workflows/guidance the user selected) where relevant:\n\n"
            + "\n\n".join(blocks))


def refine_body(db: Session, document: Document, repository: Optional[Repository], *,
                instruction: str, qa=None, reference_document_ids=None, sections=None,
                workspace_id=None, workspace_slug: Optional[str] = None,
                skill_slugs=None, auto_repair: bool = True) -> dict:
    """Produce a revised FULL spec body for ``document`` from ``instruction`` (+ optional answered Qs).

    Honors the ``refine`` capability override (external agent) when the repo binds one — fail-closed,
    contract-validated. Otherwise runs the in-app spec_writer LLM (structure-aware + AC dedupe).

    Returns ``{"revised_body", "current_body", "summary", "source", "command"}`` where ``source`` is
    ``"command_override"`` or ``"builtin"``. May raise ``command_dispatch.DispatchError`` (transport),
    ``capability_contract.ContractError`` (bad shape), ``RefineNotConfigured`` or ``RefineEmpty`` — the
    caller maps these to HTTP codes or a change-loop error (never silently falls back).
    """
    qa = qa or []
    reference_document_ids = [str(r) for r in (reference_document_ids or [])]
    # Base on the working DRAFT head when one is open (so chat edits accumulate), else the live version.
    base_rev_id = getattr(document, "draft_revision_id", None) or document.current_revision_id
    rev = (db.query(DocumentRevision).filter(DocumentRevision.id == base_rev_id).first())
    content = ((rev.content_text if rev else "") or "")

    if sections is None:
        _slug = getattr(getattr(document, "category", None), "slug", None)
        _slug_used, sections = document_template.resolve_sections(db, _slug, repository)

    # ── external override: dispatch to the bound agent, validate its output, use it ──
    override = (capability_override.resolve(db, repository, "refine")
                if repository is not None else None)
    if override is not None:
        payload = {
            "capability": "refine",
            "contract_version": capability_contract.CONTRACT_VERSION,
            "document_id": str(document.id),
            "title": document.title,
            "instruction": instruction,
            "answered_questions": qa,
            "current_spec": content,
            "sections": sections,
            "reference_document_ids": reference_document_ids,
        }
        out = command_dispatch.dispatch_sync(db, override, payload)   # DispatchError → caller maps 502
        validated = capability_contract.validate("refine", out)       # ContractError → caller maps 422
        revised = spec_body_parse.dedupe_acceptance_criteria(_strip_fence(validated["content"]))
        return {"revised_body": revised, "current_body": content,
                "summary": validated.get("summary"), "source": "command_override",
                "command": override.slug}

    # ── built-in spec_writer LLM ──
    ws_id = workspace_id if workspace_id is not None else (
        repository.workspace_id if repository is not None else None)
    creds = ai_stage_resolver.effective_creds(db, ws_id, "spec_writer")
    if not creds.api_key:
        raise RefineNotConfigured(
            "The spec writer isn't configured for this workspace yet — set an Anthropic API key in "
            "workspace settings to enable it.")
    system = (
        "You revise an existing product specification. Apply the requested change and fold in any "
        "answered clarifying questions, PRESERVING every stable identifier (G-N, NG-N, FR-N, NFR-N, "
        "AC-N) exactly, keeping all sections and each acceptance criterion's '(verifies FR-N)' "
        "reference. Output ONLY the revised Markdown spec — no preamble, no code fence.\n\n"
        + _structure_clause(sections))
    skills_block = _skills_guidance(db, ws_id, skill_slugs)
    if skills_block:
        system = system + "\n\n" + skills_block
    user = _build_prompt(document.title, instruction, qa, content)
    refs_block = _reference_context(db, reference_document_ids)
    if refs_block:
        user = f"{refs_block}\n\n{user}"
    # Authored glossary grounding (atlas #687) — canonical terminology relevant to the current doc + the
    # requested change, so a refine keeps the vocabulary coherent (repo + repo-less). Fail-open.
    from . import glossary_grounding
    _gloss = glossary_grounding.build_block(
        db, workspace_id=ws_id, scope_text=f"{instruction}\n\n{content}", repository=repository)
    if _gloss:
        user = f"{_gloss}\n\n{user}"
    revised = _strip_fence(call_llm(system, user, model=creds.model, api_key=creds.api_key,
                                    stage="spec_writer", workspace_slug=workspace_slug))
    if not revised:
        raise RefineEmpty("The refiner returned no content.")
    # Structure auto-repair (atlas #372): re-add a required section the writer dropped, before the
    # human reviews the diff. Best-effort + guarded (repair must reduce the gap, not degrade).
    if auto_repair:
        missing = _missing_sections(revised, sections)
        if missing:
            try:
                repaired = _repair_structure(revised, missing, system,
                                             model=creds.model, api_key=creds.api_key)
                if (repaired and len(repaired) >= 0.6 * len(revised)
                        and len(_missing_sections(repaired, sections)) < len(missing)):
                    revised = repaired.strip()
            except Exception:  # pragma: no cover - repair is best-effort
                logger.debug("refine structure auto-repair skipped", exc_info=True)
    revised = spec_body_parse.dedupe_acceptance_criteria(revised)
    return {"revised_body": revised, "current_body": content, "summary": None,
            "source": "builtin", "command": None}
