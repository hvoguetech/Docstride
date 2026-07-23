"""Spec export — a governed Document → an external SDD file (Spec Kit / gstack) (atlas #382).

The round-trip complement to `spec_import`. Renders the document's body sections (so prose sections
are preserved) and REGENERATES the acceptance-criteria section from the document's current
`AcceptanceCriterion` rows — so ACs edited/added inside atlas flow back out, and cross-format export
works (e.g. a `spec-kit-spec` doc → a `gstack-plan` test-matrix table). Pure `render`; `export_document`
reads the DB and calls it.
"""

from __future__ import annotations

import re
from typing import Optional

from ..models.document import AcceptanceCriterion, DocumentRevision, SpecSection

_HEADING = re.compile(r"^\s{0,3}#{2,6}\s+(.+?)\s*#*\s*$")
_H1 = re.compile(r"^\s{0,3}#\s+(.+?)\s*#*\s*$")
_AC_SECTION = re.compile(r"acceptance\s+criteri|test\s+matrix|test\s+cases?", re.IGNORECASE)
# Formats that carry ACs as a test-matrix TABLE rather than a bullet list.
_TABLE_FORMATS = ("gstack-plan",)


def split_body_sections(body: str) -> list[dict]:
    """Ordered ``[{title, text}]`` from ATX (##..######) headings; content before the first
    heading (and the level-1 title) is dropped. Pure."""
    sections: list[dict] = []
    cur: Optional[dict] = None
    for raw in (body or "").splitlines():
        if _H1.match(raw) and not _HEADING.match(raw):
            continue  # the doc title, not a section
        h = _HEADING.match(raw)
        if h:
            cur = {"title": h.group(1).strip(), "text": []}
            sections.append(cur)
            continue
        if cur is not None:
            cur["text"].append(raw)
    return [{"title": s["title"], "text": "\n".join(s["text"]).strip("\n")} for s in sections]


def _vm_label(vm: Optional[str]) -> str:
    return vm[len("automated:"):] if vm and vm.startswith("automated:") else "manual"


def render(fmt: str, title: str, sections: list[dict], acs: list[dict]) -> str:
    """Render a spec file: the title, each non-AC body section verbatim, then a regenerated
    acceptance-criteria block (a table for gstack, bullets otherwise). Pure."""
    out: list[str] = [f"# {title}", ""]
    for s in sections:
        if _AC_SECTION.search(s.get("title", "")):
            continue  # regenerated below from the governed ACs
        out.append(f"## {s['title']}")
        if s.get("text"):
            out.append(s["text"])
        out.append("")

    if acs:
        if fmt in _TABLE_FORMATS:
            out.append("## Test matrix")
            out.append("| Criterion | Category | Verify |")
            out.append("|---|---|---|")
            for a in acs:
                desc = (a.get("description") or "").replace("|", "\\|")
                out.append(f"| {desc} | {a.get('category', 'functional')} | {_vm_label(a.get('verification_method'))} |")
        else:
            out.append("## Acceptance criteria")
            for a in acs:
                ref = a.get("ref") or "AC"
                desc = a.get("description") or ""
                out.append(f"- **{ref}** {desc} _(verify: {_vm_label(a.get('verification_method'))})_")
        out.append("")
    return "\n".join(out).rstrip() + "\n"


def export_document(db, document, fmt: str) -> str:
    """Read the document's current body sections + its ACs and render to ``fmt``."""
    revision = (
        db.query(DocumentRevision)
        .filter(DocumentRevision.id == document.current_revision_id)
        .first()
    )
    body = revision.content_text if revision else ""
    sections = split_body_sections(body or "")

    sec_rows = (
        db.query(SpecSection)
        .filter(SpecSection.document_id == document.id)
        .order_by(SpecSection.position.asc())
        .all()
    )
    acs: list[dict] = []
    if sec_rows:
        rows = (
            db.query(AcceptanceCriterion)
            .filter(AcceptanceCriterion.section_id.in_([s.id for s in sec_rows]))
            .order_by(AcceptanceCriterion.position.asc())
            .all()
        )
        acs = [{"ref": a.ref, "description": a.description, "category": a.category,
                "verification_method": a.verification_method} for a in rows]
    return render(fmt, document.title, sections, acs)
