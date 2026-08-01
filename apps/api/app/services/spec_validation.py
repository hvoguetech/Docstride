"""Aggregate, type-aware spec validation — the `/validate-spec` report (atlas #531, epic #530).

ONE deterministic report that UNIONS the validators ros already has into a single typed
result: ``{passed, errors[], warnings[], summary}``. Each finding is normalized to
``{source, code, severity, section, message}``; ``passed`` = no ERROR findings.

Sources folded in:
  - doc_rules.conformance_for_document  → missing required sections + content-rule + integrity  (ERROR)
  - the acceptance-criteria bar (type-aware; prose + type-optional sections exempt)              (ERROR)
  - ears.findings_for_document          → EARS syntax, only for the ``ears-prd`` type            (WARNING)
  - spec_advisor.build_advisor_report   → LLM quality / structure / tech (when scored)           (WARNING)

Type-scoped by construction: the structural pass resolves the document TYPE's template
(``checked=false`` when the type has no template, so untyped docs aren't flagged for missing
sections); the AC bar honours the type's optional sections; type-specific validators (EARS)
run only for their type. A document is never flagged for a contract its type doesn't declare.

Deterministic (no LLM) except the advisory layer, which is READ from already-persisted scores
and only ever contributes WARNINGs — it never gates. (Architecture-artifact validation folds in
later: architecture_structure.validate operates on a parsed artifact, not a markdown body.)
"""

from __future__ import annotations

import re

from sqlalchemy.orm import Session

from ..models.document import Document, SpecSection, AcceptanceCriterion
from . import doc_rules


def _ac_missing_sections(db: Session, document: Document) -> list[str]:
    """Requirement sections with zero acceptance criteria — the same type-aware, prose-exempt
    rule as the submission AC bar (atlas #372): a section is exempt when it's narrative/prose
    (``is_prose_section``) or the document type's template marks it OPTIONAL. Empty list = the
    bar is satisfied; no sections at all = nothing to check."""
    from .spec_body_parse import is_prose_section
    from . import document_template as _dt

    sections = db.query(SpecSection).filter(SpecSection.document_id == document.id).all()
    if not sections:
        return []
    slug = document.category.slug if getattr(document, "category", None) else None
    all_titles, required_titles = _dt.template_title_sets(
        db, slug, getattr(document, "repository", None))
    missing: list[str] = []
    for s in sections:
        if is_prose_section(s.title):
            continue
        n = re.sub(r"\s+", " ", (s.title or "").strip().lower())
        if n in all_titles and n not in required_titles:   # explicitly optional in the type's template
            continue
        if db.query(AcceptanceCriterion).filter(AcceptanceCriterion.section_id == s.id).count() == 0:
            missing.append(s.title)
    return missing


def validate_document(db: Session, document: Document) -> dict:
    """Aggregate validation report for a document's current revision, scoped to its type.

    Returns ``{document_id, type, checked, passed, errors[], warnings[], summary}``. ``checked``
    mirrors the structural pass (false when the type has no template). ``passed`` is true when
    there are no ERROR findings — advisory (LLM) findings are WARNINGs and never fail the report."""
    findings: list[dict] = []
    slug = document.category.slug if getattr(document, "category", None) else None

    # 1. Deterministic structure + content rules + within-doc integrity (type-aware).
    conf = doc_rules.conformance_for_document(db, document)
    for m in conf.get("missing", []):
        findings.append({
            "source": "structure", "code": "missing_section", "severity": "error",
            "section": m.get("path") or m.get("title"),
            "message": f"Required section missing: {m.get('title')}",
        })
    for v in conf.get("rule_violations", []):
        findings.append({
            "source": "structure", "code": v.get("rule") or "rule_violation", "severity": "error",
            "section": v.get("path") or v.get("title"),
            "message": v.get("message") or f"{v.get('title')}: {v.get('rule')}",
        })

    # 2. Acceptance-criteria bar (type-aware; prose + type-optional sections exempt).
    for title in _ac_missing_sections(db, document):
        findings.append({
            "source": "acceptance_criteria", "code": "missing_acceptance_criteria",
            "severity": "error", "section": title,
            "message": f"Section '{title}' has no acceptance criteria",
        })

    # 3. Type-specific validators — run ONLY for the type that declares them.
    if slug == "ears-prd":
        from . import ears
        for f in ears.findings_for_document(db, document).get("findings", []):
            if not f.get("ok"):
                findings.append({
                    "source": "ears", "code": "ears_syntax", "severity": "warning",
                    "section": "Requirements (EARS)",
                    "message": f.get("message") or "Requirement is not valid EARS",
                })

    # 4. Advisory LLM layer (quality / structure / tech) — WARNING only, never gates. Read from
    #    already-persisted scores, so it's empty (silent) until the spec has been analysed.
    from . import spec_advisor
    for f in spec_advisor.build_advisor_report(db, document).get("findings", []):
        if f.get("status") in ("weak", "gap"):
            findings.append({
                "source": f.get("dimension") or "advisor",
                "code": f.get("check_key") or "advisor",
                "severity": "warning",
                "section": f.get("title"),
                "message": (f.get("action") or {}).get("text") or f.get("title") or "",
            })

    errors = [f for f in findings if f["severity"] == "error"]
    warnings = [f for f in findings if f["severity"] == "warning"]
    by_source: dict[str, int] = {}
    for f in findings:
        by_source[f["source"]] = by_source.get(f["source"], 0) + 1

    return {
        "document_id": str(document.id),
        "type": slug,
        "checked": bool(conf.get("checked")),
        "passed": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "summary": {"errors": len(errors), "warnings": len(warnings), "by_source": by_source},
    }
