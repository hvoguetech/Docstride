"""EARS requirement-syntax lint (atlas #381).

The one requirement notation atlas couldn't enforce: EARS (Easy Approach to Requirements Syntax,
Kiro-style). For an `ears-prd` document we validate each requirement in the "Requirements (EARS)"
section against the five EARS shapes and surface any non-conforming line as an ADVISORY
`SpecStructureCheck` (status `weak`) — the exact same surface the structure linter already uses,
so the spec-review UI renders it with no new plumbing.

Deterministic + pure at the core (`classify_requirement` / `validate_requirements`) — no LLM, so it
runs regardless of the per-workspace Anthropic key. The five shapes (all use the modal *shall*):
- ubiquitous:        "The <system> shall <response>."
- event-driven:      "When <trigger>, the <system> shall <response>."
- state-driven:      "While <state>, the <system> shall <response>."
- unwanted-behavior: "If <condition>, then the <system> shall <response>."
- optional-feature:  "Where <feature>, the <system> shall <response>."
"""

from __future__ import annotations

import re
from typing import Optional

from ..models.document import DocumentRevision

_HEADING = re.compile(r"^\s{0,3}#{2,6}\s+(.+?)\s*#*\s*$")
_BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")

# Ordered so the leading keyword picks the shape; ubiquitous ("the …") is the fallback match.
_SHAPES: list[tuple[str, re.Pattern]] = [
    ("event",      re.compile(r"^when\s+.+,?\s+the\s+.+\s+shall\s+.+", re.IGNORECASE)),
    ("state",      re.compile(r"^while\s+.+,?\s+the\s+.+\s+shall\s+.+", re.IGNORECASE)),
    ("unwanted",   re.compile(r"^if\s+.+,?\s+then\s+.+\s+shall\s+.+", re.IGNORECASE)),
    ("optional",   re.compile(r"^where\s+.+,?\s+the\s+.+\s+shall\s+.+", re.IGNORECASE)),
    ("ubiquitous", re.compile(r"^the\s+.+\s+shall\s+.+", re.IGNORECASE)),
]

_TEMPLATES = {
    "ubiquitous": "The <system> shall <response>.",
    "event": "When <trigger>, the <system> shall <response>.",
    "state": "While <state>, the <system> shall <response>.",
    "unwanted": "If <condition>, then the <system> shall <response>.",
    "optional": "Where <feature>, the <system> shall <response>.",
}


def _slug(title: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", (title or "").strip().lower()).strip("_")
    return s or "section"


def classify_requirement(line: str) -> Optional[str]:
    """The EARS shape a requirement line matches, or None if it isn't valid EARS. Pure."""
    t = (line or "").strip()
    for name, rx in _SHAPES:
        if rx.match(t):
            return name
    return None


def suggest_shape(line: str) -> str:
    """Closest EARS shape for a non-conforming line, inferred from its leading keyword. Pure."""
    t = (line or "").strip().lower()
    if t.startswith("when"):
        return "event"
    if t.startswith("while"):
        return "state"
    if t.startswith("if"):
        return "unwanted"
    if t.startswith("where"):
        return "optional"
    return "ubiquitous"


def validate_requirements(text: str) -> list[dict]:
    """Validate a requirements block. A candidate requirement is a list item OR any line containing
    "shall" (prose intros without either are skipped). Returns one finding per candidate:
    ``{index, text, shape, ok, message}``. Pure."""
    findings: list[dict] = []
    n = 0
    for raw in (text or "").splitlines():
        is_item = bool(_BULLET.match(raw))
        line = _BULLET.sub("", raw).strip()
        if not line:
            continue
        if not is_item and "shall" not in line.lower():
            continue  # not a requirement statement
        n += 1
        shape = classify_requirement(line)
        if shape:
            findings.append({"index": n, "text": line, "shape": shape, "ok": True, "message": ""})
        else:
            sug = suggest_shape(line)
            findings.append({"index": n, "text": line, "shape": None, "ok": False,
                             "message": f"Not EARS. Rewrite as {sug} — {_TEMPLATES[sug]}"})
    return findings


def extract_requirements_block(body_md: str, want_key: str = "requirements_ears") -> str:
    """Return the text under the "Requirements (EARS)" heading (until the next heading). Matches the
    section whose slug == want_key, else any heading whose slug starts with 'requirements'. Pure."""
    out: list[str] = []
    capturing = False
    for line in (body_md or "").splitlines():
        m = _HEADING.match(line)
        if m:
            if capturing:
                break  # next heading ends the block
            key = _slug(re.sub(r"<!--.*?-->", "", m.group(1)).strip())
            if key == want_key or key.startswith("requirements"):
                capturing = True
            continue
        if capturing:
            out.append(line)
    return "\n".join(out)


def findings_for_document(db, document) -> dict:
    """Validate an ``ears-prd`` document's requirements section on READ (no persistence). Returns
    ``{checked, violations, findings:[{index,text,shape,ok,message}]}``. Deterministic (no LLM);
    the structure report (`_build_structure_report`) folds this in for the review UI."""
    revision = (
        db.query(DocumentRevision)
        .filter(DocumentRevision.id == document.current_revision_id)
        .first()
    )
    if revision is None:
        return {"checked": 0, "violations": 0, "findings": []}
    findings = validate_requirements(extract_requirements_block(revision.content_text or ""))
    return {
        "checked": len(findings),
        "violations": sum(1 for f in findings if not f["ok"]),
        "findings": findings,
    }
