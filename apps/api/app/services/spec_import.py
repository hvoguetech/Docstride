"""Spec import — external SDD files (Spec Kit / gstack) → governed Document + SpecSections + ACs
(atlas #382).

The markdown body of a Spec-Kit `spec.md` / gstack plan already flows into SpecSections + draft ACs
through the normal create→extract pipeline (`spec_body_parse` + `spec_extraction`). This adds the
one thing that pipeline misses: a **test matrix / AC table** (gstack `/plan-eng-review`) — each row
becomes an acceptance criterion, and a test-reference cell becomes `verification_method =
automated:<ref>` (else manual). Pure parsing (`parse_matrix_table` / `structure_with_matrix`) is
unit-tested; `import_file` materializes the governed document.
"""

from __future__ import annotations

import re
from typing import Optional

from ..models.document import ContextType, Document, DocumentRevision
from . import chunking, document_categories
from .spec_body_parse import _infer_category, parse_body_to_structure
from .spec_extraction import persist_extraction

# Import format ids == the DocumentCategory slugs seeded in #380.
FORMATS = ("spec-kit-spec", "spec-kit-plan", "spec-kit-tasks", "gstack-plan", "ears-prd")

_HEADING = re.compile(r"^\s{0,3}#{2,6}\s+(.+?)\s*#*\s*$")
_TITLE_H1 = re.compile(r"^\s{0,3}#\s+(.+?)\s*#*\s*$")
_MATRIX_HEADING = re.compile(r"acceptance\s+criteri|test\s+matrix|test\s+cases?", re.IGNORECASE)

_DESC_COLS = ("criterion", "requirement", "scenario", "case", "behavior", "behaviour",
              "description", "expected", "acceptance", "check", "gwt")
_TEST_COLS = ("test", "verifies", "automated", "test ref", "test_ref", "evidence")
_CAT_COLS = ("category", "type", "kind")
_AC_CATEGORIES = ("functional", "performance", "security", "ux")
_EMPTY_CELL = ("", "-", "—", "n/a", "na", "todo", "tbd", "manual")


def _split_row(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.strip() for c in s.split("|")]


def _is_sep_row(cells: list[str]) -> bool:
    return bool(cells) and all(re.fullmatch(r":?-{2,}:?", c or "") for c in cells)


def parse_matrix_table(lines: list[str]) -> list[dict]:
    """Parse a markdown table into AC dicts (persist_extraction shape). Pure.

    The header row picks the description / test / category columns; each data row → one AC. A
    non-empty test-reference cell yields ``verification_method='automated:<ref>'``, else manual."""
    rows = [_split_row(l) for l in lines if l.strip().startswith("|")]
    rows = [r for r in rows if r]
    if len(rows) < 2:
        return []
    header = [h.lower() for h in rows[0]]
    body = rows[1:]
    if body and _is_sep_row(body[0]):
        body = body[1:]

    def col(names: tuple) -> Optional[int]:
        for i, h in enumerate(header):
            if any(n == h or n in h for n in names):
                return i
        return None

    di = col(_DESC_COLS)
    ti = col(_TEST_COLS)
    ci = col(_CAT_COLS)
    if di is None:
        di = 0
    acs: list[dict] = []
    for r in body:
        if _is_sep_row(r) or not any(c for c in r):
            continue
        desc = (r[di] if di < len(r) else "").strip()
        if not desc or desc == "-":
            continue
        test_ref = (r[ti].strip() if (ti is not None and ti < len(r)) else "")
        vm = f"automated:{test_ref}" if test_ref.lower() not in _EMPTY_CELL else None
        cat = (r[ci].strip().lower() if (ci is not None and ci < len(r)) else "")
        if cat not in _AC_CATEGORIES:
            cat = _infer_category(desc)
        acs.append({
            "source_span": (" | ".join(r))[:2000],
            "description": desc[:2000],
            "category": cat,
            "verification_method": vm,
        })
    return acs


def structure_with_matrix(title: str, body: str) -> dict:
    """`parse_body_to_structure` (bullets / AC: lines) PLUS test-matrix TABLE rows in AC/matrix
    sections. Returns the persist_extraction ``{"sections": [...]}`` shape. Pure."""
    base = parse_body_to_structure(title, body)
    by_title = {s["title"]: s for s in base["sections"]}

    cur_title: Optional[str] = None
    in_matrix = False
    buf: list[str] = []

    def flush() -> None:
        nonlocal buf
        if in_matrix and buf:
            acs = parse_matrix_table(buf)
            if acs:
                sec = by_title.get(cur_title)
                if sec is None:
                    sec = {"title": (cur_title or "")[:500], "acceptance_criteria": [],
                           "test_case_specs": []}
                    by_title[cur_title] = sec
                    base["sections"].append(sec)
                have = {a["description"].strip().lower() for a in sec["acceptance_criteria"]}
                for a in acs:
                    if a["description"].strip().lower() not in have:
                        sec["acceptance_criteria"].append(a)
        buf = []

    for raw in (body or "").splitlines():
        h = _HEADING.match(raw)
        if h:
            flush()
            cur_title = h.group(1).strip()
            in_matrix = bool(_MATRIX_HEADING.search(cur_title))
            continue
        if in_matrix and raw.strip().startswith("|"):
            buf.append(raw)
    flush()
    return base


def title_from_body(text: str) -> Optional[str]:
    """The level-1 heading, else the first non-empty line."""
    for raw in (text or "").splitlines():
        m = _TITLE_H1.match(raw)
        if m:
            return m.group(1).strip()[:200]
    for raw in (text or "").splitlines():
        if raw.strip():
            return raw.strip()[:200]
    return None


def import_file(db, repository, current_user, fmt: str, text: str,
                title: Optional[str] = None) -> tuple[Document, dict]:
    """Materialize an external SDD file into a governed Document (category == fmt) + SpecSections +
    draft ACs (incl. test-matrix rows). Commits. Returns (document, extraction_counts)."""
    if fmt not in FORMATS:
        raise ValueError(f"unknown import format {fmt!r}; expected one of {FORMATS}")
    title = title or title_from_body(text) or fmt
    category = document_categories.resolve(db, repository.workspace_id, category=fmt)
    ctype = category.default_context_type if category else ContextType.durable_knowledge

    document = Document(
        repository_id=repository.id,
        title=title,
        author_id=current_user.id,
        context_type=ctype,
        authored_by_type=getattr(current_user, "user_type", "human") or "human",
        category_id=category.id if category else None,
    )
    db.add(document)
    db.flush()

    try:  # FGA placement: author + repository. No-op while off.
        from ..rbac import fga
        fga.set_document_placement(document.id, current_user.username, repo_id=repository.id)
    except Exception:
        pass

    revision = DocumentRevision(
        document_id=document.id, revision_number=1, editor_id=current_user.id,
        title=title, content_text=text, summary=f"Imported from {fmt}",
    )
    db.add(revision)
    db.flush()
    document.current_revision_id = revision.id

    counts = persist_extraction(db, document, structure_with_matrix(title, text))
    chunking.reindex_document(db, document)
    db.commit()
    db.refresh(document)
    return document, counts
