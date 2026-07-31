"""Deterministic (no-LLM) parse of a spec's markdown body into the structure that
:func:`app.services.spec_extraction.persist_extraction` consumes — the keyless floor and
complement to LLM `spec_extraction` (which no-ops without an Anthropic key).

Conservative by design:
  * Sections come from ATX headings (``##``..``######``); the level-1 ``#`` title is skipped.
  * Acceptance criteria come from explicit ``AC:``-prefixed lines anywhere in a section, OR
    any bullet under a heading whose title mentions "acceptance criteria".
  * Each AC's ``source_span`` is the verbatim source line, so persist_extraction's
    span-verification passes; ACs land as drafts (``not_met``).
Only sections that contain >=1 detected AC are emitted, so a spec with no detectable ACs is
a no-op (persist_extraction creates nothing).
"""
from __future__ import annotations

import logging
import re
from typing import Optional

from sqlalchemy.orm import Session

from ..core.database import SessionLocal
from ..models.document import Document, DocumentRevision
from .spec_extraction import persist_extraction

logger = logging.getLogger(__name__)

# ATX heading, level 2-6 (level-1 "# Title" is the document title, not a section).
_HEADING = re.compile(r"^\s{0,3}(#{2,6})\s+(.+?)\s*#*\s*$")
# An explicit acceptance-criterion line: "AC:", "- AC:", "* AC-3 —", "1. AC:", and the
# spec_writer bold-inline form "**AC-1** (verifies FR-1): …" — optional ** markers around the
# AC<id> token and an optional parenthetical (e.g. "(verifies FR-1)") before the separator.
_AC_LINE = re.compile(
    r"^\s*(?:[-*+]|\d+[.)])?\s*(?:\*\*)?\s*AC\b[-\w]*\s*(?:\*\*)?\s*(?:\([^)]*\))?\s*[:\-—]\s*(.+\S)\s*$",
    re.IGNORECASE,
)
# A bullet line — only treated as an AC when inside an "acceptance criteria" section.
_BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(.+\S)\s*$")
_AC_HEADING = re.compile(r"acceptance\s+criteri", re.IGNORECASE)

# Narrative/context sections carry no directly-testable behavior, so the acceptance-criteria bar
# (PM submit-for-review + the issue ``has_acceptance_criteria`` gate) does NOT require ACs on them
# — only on "requirement" sections. Heuristic by title (matched against the START of the heading,
# so plurals like "Risks"/"Goals" are covered); a template-driven required/optional model
# supersedes this (spec #372). Erring toward exemption is deliberate: the reviewer still reviews,
# and over-blocking prose sections is the friction we're removing.
PROSE_SECTION_PREFIXES = (
    "goal", "non-goal", "objective", "overview", "summary", "abstract", "background", "context",
    "problem", "motivation", "why", "scope", "out of scope", "out-of-scope", "assumption",
    "constraint", "risk", "rollout", "roll-out", "timeline", "milestone", "open question",
    "question", "reference", "appendix", "glossary", "resolved", "decision", "dependenc", "reuse",
    "note", "future work", "success metric", "metric", "definition", "terminology", "prior art",
    "alternative",
)


def is_prose_section(title: str) -> bool:
    """True if a spec section is narrative/context (no acceptance criteria expected) — e.g. Goal,
    Overview, Risks, Rollout, Open questions, Reuse/Dependencies. Used by the AC bar so prose
    sections don't block an otherwise well-specified spec."""
    t = (title or "").strip().lstrip("#").strip().lower()
    return any(t.startswith(p) for p in PROSE_SECTION_PREFIXES)

# Coarse category inference from the criterion text (defaults to functional).
_CATEGORY_HINTS = (
    ("performance", ("performance", "latency", "throughput", "p95", "p99", "scale", "concurren")),
    ("security", ("security", "auth", "permission", "human-only", "waive", "secret", "token", "rbac")),
    ("ux", ("usability", "accessib", "empty state", "error state", "ux")),
)


# A labeled acceptance-criterion line — captures the ref token (AC-1) and description, in the shapes
# the writer emits: "**AC-1** (verifies FR-1): …", "AC-1: …", "- AC-1 — …". Used to de-duplicate ACs
# a writer/refiner re-emitted (same AC-N appearing twice in the body).
_AC_REF_LINE = re.compile(
    r"^\s*(?:[-*+]|\d+[.)])?\s*(?:\*\*)?\s*(AC-\d+)\b\s*(?:\*\*)?\s*(?:\([^)]*\))?\s*[:\-—]\s*(.+\S)\s*$",
    re.IGNORECASE,
)


def dedupe_acceptance_criteria(md: str) -> str:
    """Drop duplicate LABELED acceptance-criterion lines from a spec body, keeping the FIRST of each.
    A line is a duplicate when its AC ref (AC-N) was already seen, OR its normalized description was
    already seen under another ref — guards against a writer/refiner re-emitting the same AC (which
    surfaces as "duplicate ACs with the same AC-N"). Non-AC lines are untouched and order/formatting
    is otherwise preserved; unlabeled bullet ACs are left alone (nothing to collide on)."""
    if not md:
        return md
    seen_refs: set[str] = set()
    seen_desc: set[str] = set()
    out: list[str] = []
    for line in md.splitlines():
        m = _AC_REF_LINE.match(line)
        if m:
            ref = m.group(1).upper()
            desc_norm = re.sub(r"\s+", " ", m.group(2).strip().lower())
            if ref in seen_refs or (desc_norm and desc_norm in seen_desc):
                continue  # duplicate AC — drop this line
            seen_refs.add(ref)
            if desc_norm:
                seen_desc.add(desc_norm)
        out.append(line)
    result = "\n".join(out)
    if md.endswith("\n") and not result.endswith("\n"):
        result += "\n"
    return result


def _infer_category(text: str) -> str:
    low = text.lower()
    for cat, hints in _CATEGORY_HINTS:
        if any(h in low for h in hints):
            return cat
    return "functional"


def _strip_ac_prefix(text: str) -> str:
    """Drop a leading ``AC:``/``AC-3:`` prefix an author may have typed on a bullet."""
    return re.sub(r"^AC\b[-\w]*\s*[:\-—]\s*", "", text, flags=re.IGNORECASE).strip()


def parse_body_to_structure(title: str, content: str) -> dict:
    """Markdown body -> ``{"sections": [{title, acceptance_criteria, test_case_specs}]}``.

    Same shape as ``spec_extraction.extract_from_text`` output, so ``persist_extraction``
    consumes it directly. Only sections with >=1 detected AC are returned."""
    sections: list[dict] = []
    cur_title: Optional[str] = None
    cur_acs: list[dict] = []
    in_ac_section = False

    def flush() -> None:
        if cur_title is not None and cur_acs:
            sections.append({
                "title": cur_title[:500],
                "acceptance_criteria": list(cur_acs),
                "test_case_specs": [],
            })

    for raw in (content or "").splitlines():
        heading = _HEADING.match(raw)
        if heading:
            flush()
            cur_title = heading.group(2).strip()
            cur_acs = []
            in_ac_section = bool(_AC_HEADING.search(cur_title))
            continue
        if cur_title is None:
            continue  # preamble before the first section heading

        desc: Optional[str] = None
        ac_match = _AC_LINE.match(raw)
        if ac_match:
            desc = ac_match.group(1).strip()
        elif in_ac_section:
            bullet = _BULLET.match(raw)
            if bullet:
                desc = _strip_ac_prefix(bullet.group(1).strip())

        if desc:
            cur_acs.append({
                "source_span": raw.strip(),   # verbatim → persist_extraction span-verify passes
                "description": desc[:2000],
                "category": _infer_category(desc),
                "verification_method": None,  # manual
            })

    flush()
    return {"sections": sections}


def parse_body_to_tree(title: str, content: str) -> dict:
    """Nested variant of :func:`parse_body_to_structure` (atlas #410) — heading LEVEL nests
    subsections under their parent via ``children``; each node carries ``level`` + detected
    ``acceptance_criteria``. Emits every heading node; ``persist_extraction`` prunes empty ones via
    lazy creation, so only AC-bearing sections (and the parents they hang under) become rows."""
    root: list[dict] = []
    stack: list[tuple[int, dict]] = []
    cur: Optional[dict] = None
    in_ac_section = False
    for raw in (content or "").splitlines():
        heading = _HEADING.match(raw)
        if heading:
            level = len(heading.group(1))
            t = heading.group(2).strip()
            node = {"title": t[:500], "level": level,
                    "acceptance_criteria": [], "test_case_specs": [], "children": []}
            while stack and stack[-1][0] >= level:
                stack.pop()
            (stack[-1][1]["children"] if stack else root).append(node)
            stack.append((level, node))
            cur = node
            in_ac_section = bool(_AC_HEADING.search(t))
            continue
        if cur is None:
            continue
        desc: Optional[str] = None
        ac_match = _AC_LINE.match(raw)
        if ac_match:
            desc = ac_match.group(1).strip()
        elif in_ac_section:
            bullet = _BULLET.match(raw)
            if bullet:
                desc = _strip_ac_prefix(bullet.group(1).strip())
        if desc:
            cur["acceptance_criteria"].append({
                "source_span": raw.strip(),
                "description": desc[:2000],
                "category": _infer_category(desc),
                "verification_method": None,
            })
    return {"sections": root}


def structure_from_body(db: Session, document: Document) -> dict:
    """Parse the document's current-revision body → sections + draft ACs and persist via
    ``persist_extraction`` on the CALLER's session (does NOT commit — the caller's
    transaction owns it). Deterministic; no LLM/key. Returns persist_extraction's counts."""
    revision = (
        db.query(DocumentRevision)
        .filter(DocumentRevision.id == document.current_revision_id)
        .first()
    )
    content = revision.content_text if revision else None
    if not content:
        return {"acs_created": 0, "specs_created": 0, "dropped": 0, "skipped": "no content"}
    # Nested (atlas #410) — persist subsections as first-class rows so each can carry its own ACs.
    parsed = parse_body_to_tree(document.title, content)
    return persist_extraction(db, document, parsed)


def run_body_parse_for_document(document_id: str) -> dict:
    """Own-session entry point (background/CLI): load the doc, structure it from the body,
    commit. Best-effort — never raises, mirroring ``run_extraction_for_document``."""
    db: Session = SessionLocal()
    try:
        document = db.query(Document).filter(Document.id == document_id).first()
        if document is None:
            return {"skipped": True, "reason": "document not found"}
        result = structure_from_body(db, document)
        db.commit()
        return {"skipped": False, **result}
    except Exception:  # best-effort; must not break the request that triggered it
        db.rollback()
        logger.exception("deterministic body-parse failed for document %s", document_id)
        return {"skipped": True, "reason": "error"}
    finally:
        db.close()
