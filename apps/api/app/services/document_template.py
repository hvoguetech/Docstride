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

_HEADING = re.compile(r"^\s{0,3}(#{2,6})\s+(.+?)\s*#*\s*$")   # group1 = hashes (level), group2 = title(+annotations)
_COMMENT = re.compile(r"<!--(.*?)-->", re.DOTALL)


def _slug(title: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", (title or "").strip().lower()).strip("_")
    return s or "section"


def _parse_rules(text: str) -> tuple[list[str], bool, bool]:
    """Extract rule tokens from any ``<!-- required, ears, min_items:3 -->`` comments in ``text``.
    Returns ``(rules, optional, required)`` — ``optional``/``required`` are pulled out (they set the
    presence flag); the rest (ears, ac, min_items:N, must_contain:table, …) stay in ``rules`` for the
    linter to interpret (parsed here, enforced in the rule engine, atlas #405)."""
    toks: list[str] = []
    for m in _COMMENT.finditer(text or ""):
        for part in re.split(r"[,\s]+", m.group(1).strip()):
            part = part.strip().lower()
            if part:
                toks.append(part)
    optional = "optional" in toks
    required = "required" in toks
    rules = [t for t in toks if t not in ("optional", "required")]
    return rules, optional, required


def parse_template_md(body_md: str) -> list[dict]:
    """Parse a markdown template body into a NESTED section tree (atlas #406).

    Each ``##``..``######`` heading is a node; heading LEVEL nests it (``###`` under the nearest
    ``##``, etc.) via ``children``. A ``<!-- optional -->`` marker makes a node optional (default
    required); other rule tokens in ``<!-- ... -->`` (ears, ac, min_items:N, must_contain:X, …) are
    collected into ``rules`` (parsed now, enforced by the rule engine later). The first prose line
    under a heading becomes its ``hint``. Top-level ``##`` nodes remain the root list, so flat
    consumers are unaffected (nesting/rules are additive)."""
    root: list[dict] = []
    stack: list[tuple[int, dict]] = []  # (level, node)
    cur: Optional[dict] = None
    for line in (body_md or "").splitlines():
        m = _HEADING.match(line)
        if m:
            level = len(m.group(1))
            raw = m.group(2)
            rules, optional, required = _parse_rules(raw)
            title = _COMMENT.sub("", raw).strip()
            node = {
                "key": _slug(title), "title": title, "hint": "",
                "required": False if (optional and not required) else True,
                "rules": rules, "level": level, "children": [],
            }
            while stack and stack[-1][0] >= level:
                stack.pop()
            (stack[-1][1]["children"] if stack else root).append(node)
            stack.append((level, node))
            cur = node
        elif cur is not None:
            body_rules, optional, required = _parse_rules(line)
            if body_rules:
                cur["rules"] = list(dict.fromkeys(cur["rules"] + body_rules))
            if optional:
                cur["required"] = False
            if required:
                cur["required"] = True
            t = _COMMENT.sub("", line).strip()
            if t and not cur["hint"]:
                cur["hint"] = t
    return root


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
    # Architecture Decision Record — canonical Nygard/MADR structure. Append-only: a new ADR
    # supersedes an old one rather than editing it.
    "adr": [
        _s("status", "Status", "Proposed / Accepted / Deprecated / Superseded (link the ADR that replaces this one)."),
        _s("context", "Context", "The problem, the architectural forces at play, and the constraints."),
        _s("decision", "Decision", "The change we're making — stated in full, active voice ('We will …')."),
        _s("consequences", "Consequences", "What becomes easier or harder as a result — positive AND negative."),
        _s("alternatives", "Alternatives Considered", "Options weighed and why they were not chosen.", required=False),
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
    # ── SDD format-conformance templates (atlas #380) ──────────────────────────────────────
    # Requirement-bearing formats: requirement + AC sections are required (the AC bar gates them);
    # prose/support sections are optional. Section keys == slug(title) so DB-template and importer
    # paths agree with these code defaults.
    "spec-kit-spec": [
        _s("overview", "Overview", "One-paragraph summary of the feature and the user/business outcome.", required=False),
        _s("user_scenarios", "User scenarios", "Primary user stories: as a <role>, I want <goal> so that <benefit>.", required=False),
        _s("functional_requirements", "Functional requirements", "Numbered FR-N — concrete, testable behaviors; no implementation detail."),
        _s("non_functional_requirements", "Non-functional requirements", "Numbered NFR-N — perf/security/accessibility with the threshold stated.", required=False),
        _s("key_entities", "Key entities", "Domain nouns and their relationships (no schema — that's the plan).", required=False),
        _s("acceptance_criteria", "Acceptance criteria", "Atomic, observable, testable pass/fail conditions; one AC per FR where possible."),
        _s("out_of_scope", "Out of scope", "Explicit non-goals for this feature.", required=False),
        _s("open_questions", "Open questions", "Unresolved questions shaping or blocking the spec.", required=False),
    ],
    "ears-prd": [
        _s("goal", "Goal", "What this achieves and the outcome it drives.", required=False),
        _s("users_context", "Users & context", "Who uses this and the operating context/constraints.", required=False),
        _s("requirements_ears", "Requirements (EARS)", "Each requirement in EARS syntax (ubiquitous / event / state / unwanted / optional)."),
        _s("acceptance_criteria", "Acceptance criteria", "Atomic, observable, testable pass/fail conditions bound to the requirements above."),
        _s("non_goals", "Non-goals", "Explicitly out of scope.", required=False),
        _s("risks_open_questions", "Risks & open questions", "Known risks and unresolved questions.", required=False),
    ],
    # Plan-family formats: structure-only artifacts (not the AC-bearing primary spec), so their
    # required sections gate on PRESENCE, not on acceptance criteria.
    "spec-kit-plan": [
        _s("technical_context", "Technical context", "Language/framework/versions, constraints, and the guardrails this must honor."),
        _s("architecture", "Architecture", "Components and responsibilities; an ASCII diagram of the flow."),
        _s("data_model", "Data model", "Entities/tables, fields, types, relationships.", required=False),
        _s("contracts", "Contracts", "Endpoints/interfaces: request/response shapes, status codes, events.", required=False),
        _s("phases", "Phases", "Ordered implementation phases, each a coherent shippable slice."),
        _s("complexity_risks", "Complexity & risks", "Known complexity, risks, and mitigations.", required=False),
    ],
    "spec-kit-tasks": [
        _s("tasks", "Tasks", "Ordered, dependency-aware task list; each maps to one issue and one PR."),
        _s("parallelizable", "Parallelizable", "Tasks with no ordering dependency that can run concurrently.", required=False),
        _s("definition_of_done", "Definition of done", "Every task closed, all ACs met with evidence, tests green."),
    ],
    "gstack-plan": [
        _s("scope", "Scope", "Locked scope after CEO review; mid-sprint changes require re-review."),
        _s("architecture", "Architecture", "The architecture decision as an ASCII diagram; confusion-protocol decisions explicit."),
        _s("test_matrix", "Test matrix", "Each row a case that becomes an acceptance criterion (functional / edge / regression)."),
        _s("design_review", "Design review", "Design audit outcome (0–10 per dimension) and required fixes.", required=False),
        _s("definition_of_done", "Definition of done", "Coverage target, review sign-offs, ship checklist."),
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
