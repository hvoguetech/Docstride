"""Document-type structure registry (atlas #372).

Resolve a document category's required-structure — the ONE source of truth the structure linter
(and later the generator + scaffolding + the AC bar) reads. Precedence mirrors ``prompt_registry``:
repo template → workspace template → platform template → code default. Sections are
``[{key, title, hint, required}]``; only ``required`` sections gate — the durable replacement for
``spec_body_parse.is_prose_section``.
"""

from __future__ import annotations

import logging
import re
from typing import Optional

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

_HEADING = re.compile(r"^\s{0,3}#{2,6}\s+(.+?)\s*#*\s*$")
_OPTIONAL = re.compile(r"<!--\s*optional\s*-->", re.IGNORECASE)
_REQUIRED = re.compile(r"<!--\s*required\s*-->", re.IGNORECASE)


def _slug(title: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", (title or "").strip().lower()).strip("_")
    return s or "section"


def parse_template_md(body_md: str) -> list[dict]:
    """Parse a markdown template body into ordered sections. Each ``##``..``######`` heading is a
    section; a ``<!-- optional -->`` marker (in the heading or its body) makes it optional (default
    required); the first prose line under a heading becomes its ``hint`` (author guidance)."""
    sections: list[dict] = []
    cur: Optional[dict] = None
    for line in (body_md or "").splitlines():
        m = _HEADING.match(line)
        if m:
            raw = m.group(1)
            optional = bool(_OPTIONAL.search(raw))
            title = re.sub(r"<!--.*?-->", "", raw).strip()
            cur = {"key": _slug(title), "title": title, "hint": "", "required": not optional}
            sections.append(cur)
        elif cur is not None:
            if _OPTIONAL.search(line):
                cur["required"] = False
                continue
            if _REQUIRED.search(line):
                cur["required"] = True
                continue
            t = line.strip()
            if t and not cur["hint"]:
                cur["hint"] = t
    return sections


def _s(key: str, title: str, hint: str, required: bool = True) -> dict:
    return {"key": key, "title": title, "hint": hint, "required": required}


# Platform code defaults per built-in category — used when no DB template is defined. Every
# built-in document type gets a real structure out of the box (not just backend-dev). DB templates
# (author-editable) override these per scope.
CODE_DEFAULT_TEMPLATES: dict[str, list[dict]] = {
    "backend-dev": [
        _s("goal", "Goal", "The objective — what this backend work achieves and why."),
        _s("scope", "In scope / out of scope", "Explicit in-scope and out-of-scope boundaries."),
        _s("workflow", "Workflow diagram", "The end-to-end flow (sequence/steps), ideally a diagram."),
        _s("state_model", "State model", "States and transitions for the entities involved."),
        _s("functional_requirements", "Functional requirements", "Concrete behaviors the system must implement."),
        _s("data_model", "Data model", "Tables/entities, fields, types, relationships."),
        _s("api_contract", "API contract", "Endpoints, request/response shapes, status codes."),
        _s("permissions", "Permission rules", "Who may do what; authz rules per action."),
        _s("error_handling", "Error handling", "Failure modes, error responses, edge cases."),
        _s("acceptance_criteria", "Acceptance criteria", "Concrete pass/fail conditions."),
        _s("tests_expected", "Tests expected", "The tests that must exist to verify this."),
        _s("files_to_modify", "Existing files/modules to modify", "The concrete code surfaces to touch.", required=False),
        _s("do_not_change", "Things not to change", "Explicit guardrails — what must stay untouched.", required=False),
    ],
    "product-spec": [
        _s("goal", "Goal", "What this achieves and the user/business outcome."),
        _s("problem", "Problem & users", "The problem, who has it, and why it matters now."),
        _s("requirements", "Requirements", "Concrete functional requirements — what the product must do."),
        _s("acceptance_criteria", "Acceptance criteria", "Concrete pass/fail conditions per requirement."),
        _s("non_goals", "Non-goals", "What is explicitly out of scope.", required=False),
        _s("risks", "Risks & open questions", "Known risks and unresolved questions.", required=False),
        _s("rollout", "Rollout", "How this ships / is measured.", required=False),
    ],
    "design-doc": [
        _s("goal", "Goal", "What this design achieves and why."),
        _s("context", "Context / background", "Existing state and constraints that shape the design.", required=False),
        _s("design", "Proposed design", "The design — components, flow, key decisions."),
        _s("data_model", "Data model", "Entities/tables, fields, relationships.", required=False),
        _s("interfaces", "APIs / interfaces", "The interfaces this exposes or consumes.", required=False),
        _s("alternatives", "Alternatives considered", "Options weighed and why this one.", required=False),
        _s("acceptance_criteria", "Acceptance criteria", "Concrete pass/fail conditions."),
        _s("risks", "Risks & open questions", "Known risks and unresolved questions.", required=False),
    ],
    "architecture": [
        _s("overview", "Overview", "What the system is and its purpose."),
        _s("components", "Components", "The major components and their responsibilities."),
        _s("data_flow", "Data flow", "How data/requests move through the system."),
        _s("interfaces", "Interfaces", "External/internal interfaces and contracts.", required=False),
        _s("constraints", "Constraints", "Non-functional constraints (scale, latency, security).", required=False),
        _s("risks", "Risks & trade-offs", "Key trade-offs and risks.", required=False),
    ],
    "decision-record": [
        _s("context", "Context", "The situation and forces prompting the decision."),
        _s("decision", "Decision", "What was decided."),
        _s("consequences", "Consequences", "Resulting trade-offs, positive and negative."),
        _s("alternatives", "Alternatives", "Options considered and rejected.", required=False),
        _s("status", "Status", "Proposed / accepted / superseded.", required=False),
    ],
    "runbook": [
        _s("purpose", "Purpose", "What this runbook is for and when to use it."),
        _s("prerequisites", "Prerequisites", "Access, tools, preconditions.", required=False),
        _s("steps", "Steps", "The ordered procedure."),
        _s("verification", "Verification", "How to confirm success."),
        _s("rollback", "Rollback", "How to undo / recover.", required=False),
    ],
    "research-note": [
        _s("question", "Question", "The question being explored."),
        _s("findings", "Findings", "What was learned."),
        _s("evidence", "Evidence", "Sources, data, references.", required=False),
        _s("open_questions", "Open questions", "What's still unresolved.", required=False),
        _s("recommendation", "Recommendation", "Suggested next step, if any.", required=False),
    ],
    # Fallback for any type without a specific structure.
    "default": [
        _s("goal", "Goal", "What this achieves and why."),
        _s("scope", "In scope / out of scope", "Explicit boundaries.", required=False),
        _s("functional_requirements", "Functional requirements", "Concrete required behaviors."),
        _s("acceptance_criteria", "Acceptance criteria", "Concrete pass/fail conditions."),
        _s("risks", "Risks & open questions", "Known risks and unresolved questions.", required=False),
    ],
}


def _lookup_db_template(db: Session, slug: str, repository, workspace):
    """First DB template for ``slug`` in scope order repo → workspace → platform, or None."""
    from ..models.document_template import DocumentTemplate
    base = db.query(DocumentTemplate).filter(DocumentTemplate.category_slug == slug)
    if repository is not None:
        row = base.filter(DocumentTemplate.scope == "repo",
                          DocumentTemplate.repository_id == repository.id).first()
        if row is not None:
            return row
    ws_id = workspace.id if workspace is not None else getattr(repository, "workspace_id", None)
    if ws_id is not None:
        row = base.filter(DocumentTemplate.scope == "workspace",
                          DocumentTemplate.workspace_id == ws_id).first()
        if row is not None:
            return row
    return base.filter(DocumentTemplate.scope == "platform").first()


def resolve_sections(db: Optional[Session], category_slug: Optional[str],
                     repository=None, workspace=None) -> tuple[str, list[dict]]:
    """Return ``(slug_used, sections)`` for a category. A DB template (repo → workspace → platform)
    wins; otherwise the code default for the type; otherwise the generic ``default`` structure.

    The DB lookup is guarded — if the ``document_templates`` table doesn't exist yet (pre-migration)
    it silently falls back to the code defaults, so the linter never depends on the migration."""
    slug = category_slug or "default"
    if db is not None:
        try:
            tmpl = _lookup_db_template(db, slug, repository, workspace)
        except Exception:  # table absent (pre-migration) / lookup failed → code defaults
            logger.debug("document_template lookup failed for %s; using code defaults", slug, exc_info=True)
            tmpl = None
            # A failed query leaves the session in a broken transaction; roll it back so the
            # caller's session stays usable (the table not existing yet must never 500 a request).
            try:
                db.rollback()
            except Exception:
                pass
        if tmpl is not None and tmpl.sections:
            return slug, list(tmpl.sections)
    if slug in CODE_DEFAULT_TEMPLATES:
        return slug, CODE_DEFAULT_TEMPLATES[slug]
    return "default", CODE_DEFAULT_TEMPLATES["default"]


def _norm_title(t: str) -> str:
    return re.sub(r"\s+", " ", (t or "").strip().lower())


def template_title_sets(db, category_slug, repository=None, workspace=None) -> tuple[set, set]:
    """``(all_titles, required_titles)`` (normalized) for a category's resolved template — used by
    the AC bar to exempt sections a type explicitly marks OPTIONAL (atlas #372)."""
    _slug, sections = resolve_sections(db, category_slug, repository, workspace)
    allt = {_norm_title(s.get("title", "")) for s in sections}
    req = {_norm_title(s.get("title", "")) for s in sections if s.get("required", True)}
    return allt, req
