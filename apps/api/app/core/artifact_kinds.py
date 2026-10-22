"""Typed artifacts — the allowed document kinds and per-kind revision validation.

A Document is one of these kinds (``Document.artifact_kind``). ``markdown`` is the existing Tiptap
spec/document and is not validated here (its content is unchanged). Every other kind stores its
editor state in ``DocumentRevision.content_json`` and a plain-text form in ``content_text`` (used
for search, chunking and agents); ``content_html`` stays empty so artifact payloads (mockup HTML in
particular) are never served as page HTML.

    kind        content_json                                   content_text
    ----------  ---------------------------------------------  ---------------------------------
    mermaid     {"source": str}                                the Mermaid source
    datamodel   {"source": str, "layout": {name: {x, y}}}      the Prisma schema source
    mockup      {"html": str}                                  visible text of the HTML
    excalidraw  {"elements": [...], "appState": {}, "files": {}}  text labels of the elements

Only ``markdown`` documents are specs: the structure linter, quality scoring and AC extraction
skip every other kind (see ``is_spec_kind``).
"""
from __future__ import annotations

import html as _html
import json
import re
from dataclasses import dataclass
from typing import Any, Callable, Optional

MARKDOWN = "markdown"
MERMAID = "mermaid"
DATAMODEL = "datamodel"
MOCKUP = "mockup"
EXCALIDRAW = "excalidraw"

ARTIFACT_KINDS: tuple[str, ...] = (MARKDOWN, MERMAID, DATAMODEL, MOCKUP, EXCALIDRAW)
VISUAL_KINDS: tuple[str, ...] = (MERMAID, DATAMODEL, MOCKUP, EXCALIDRAW)

# Per-revision size cap for visual artifacts (serialized content_json). Large Excalidraw scenes
# with embedded images are the main risk; 2 MB keeps revisions cheap to store and load.
MAX_ARTIFACT_BYTES = 2 * 1024 * 1024
MAX_EXCALIDRAW_ELEMENTS = 5000


class ArtifactValidationError(ValueError):
    """Raised when a revision's content does not fit its document kind (→ HTTP 422)."""


@dataclass(frozen=True)
class NormalizedRevision:
    content_json: Any
    content_html: str
    content_text: str


def coerce_kind(kind: Optional[str]) -> str:
    """Normalize a requested kind; ``None``/empty → markdown. Unknown kinds raise."""
    if kind is None or str(kind).strip() == "":
        return MARKDOWN
    k = str(kind).strip().lower()
    if k not in ARTIFACT_KINDS:
        raise ArtifactValidationError(
            f"Unknown artifact kind '{kind}'. Allowed: {', '.join(ARTIFACT_KINDS)}"
        )
    return k


def is_spec_kind(kind: Optional[str]) -> bool:
    """True when the spec pipeline (linter, scoring, extraction) applies to this kind."""
    return (kind or MARKDOWN) == MARKDOWN


def _as_dict(content_json: Any, kind: str) -> dict:
    if isinstance(content_json, str):
        try:
            content_json = json.loads(content_json)
        except ValueError as e:
            raise ArtifactValidationError(f"{kind}: content_json is not valid JSON") from e
    if not isinstance(content_json, dict):
        raise ArtifactValidationError(f"{kind}: content_json must be an object")
    return content_json


def _require_str(d: dict, key: str, kind: str) -> str:
    v = d.get(key)
    if not isinstance(v, str):
        raise ArtifactValidationError(f"{kind}: content_json.{key} must be a string")
    return v


_TAG_RE = re.compile(r"<[^>]+>")
_SCRIPT_STYLE_RE = re.compile(r"<(script|style)\b[^>]*>.*?</\1\s*>", re.IGNORECASE | re.DOTALL)
_WS_RE = re.compile(r"\s+")


def html_visible_text(markup: str) -> str:
    """Best-effort visible text of an HTML document (for search/agents), without scripts/styles."""
    no_code = _SCRIPT_STYLE_RE.sub(" ", markup or "")
    return _WS_RE.sub(" ", _html.unescape(_TAG_RE.sub(" ", no_code))).strip()


def _excalidraw_text(elements: list) -> str:
    labels = []
    for el in elements:
        if isinstance(el, dict) and el.get("type") == "text" and not el.get("isDeleted"):
            t = el.get("text") or el.get("originalText")
            if isinstance(t, str) and t.strip():
                labels.append(t.strip())
    return "\n".join(labels)


def _normalize_mermaid(d: dict) -> NormalizedRevision:
    src = _require_str(d, "source", MERMAID)
    return NormalizedRevision({"source": src}, "", src)


def _normalize_datamodel(d: dict) -> NormalizedRevision:
    src = _require_str(d, "source", DATAMODEL)
    layout = d.get("layout") or {}
    if not isinstance(layout, dict):
        raise ArtifactValidationError("datamodel: content_json.layout must be an object")
    clean_layout: dict[str, dict[str, float]] = {}
    for name, pos in layout.items():
        if not isinstance(pos, dict):
            raise ArtifactValidationError(f"datamodel: layout['{name}'] must be {{x, y}}")
        try:
            clean_layout[str(name)] = {"x": float(pos.get("x", 0)), "y": float(pos.get("y", 0))}
        except (TypeError, ValueError) as e:
            raise ArtifactValidationError(f"datamodel: layout['{name}'] has non-numeric x/y") from e
    return NormalizedRevision({"source": src, "layout": clean_layout}, "", src)


def _normalize_mockup(d: dict) -> NormalizedRevision:
    markup = _require_str(d, "html", MOCKUP)
    return NormalizedRevision({"html": markup}, "", html_visible_text(markup))


def _normalize_excalidraw(d: dict) -> NormalizedRevision:
    elements = d.get("elements")
    if not isinstance(elements, list):
        raise ArtifactValidationError("excalidraw: content_json.elements must be a list")
    if len(elements) > MAX_EXCALIDRAW_ELEMENTS:
        raise ArtifactValidationError(
            f"excalidraw: too many elements ({len(elements)} > {MAX_EXCALIDRAW_ELEMENTS})"
        )
    app_state = d.get("appState") or {}
    files = d.get("files") or {}
    if not isinstance(app_state, dict) or not isinstance(files, dict):
        raise ArtifactValidationError("excalidraw: appState and files must be objects")
    return NormalizedRevision(
        {"elements": elements, "appState": app_state, "files": files}, "", _excalidraw_text(elements)
    )


_NORMALIZERS: dict[str, Callable[[dict], NormalizedRevision]] = {
    MERMAID: _normalize_mermaid,
    DATAMODEL: _normalize_datamodel,
    MOCKUP: _normalize_mockup,
    EXCALIDRAW: _normalize_excalidraw,
}


def normalize_revision(
    kind: str, content_json: Any, content_html: str = "", content_text: str = ""
) -> NormalizedRevision:
    """Validate a revision for ``kind`` and return the content to store.

    ``markdown`` passes through untouched. Visual kinds are validated, size-capped, and get a
    derived ``content_text`` and an empty ``content_html``.
    """
    kind = coerce_kind(kind)
    if kind == MARKDOWN:
        return NormalizedRevision(content_json, content_html or "", content_text or "")
    d = _as_dict(content_json, kind)
    size = len(json.dumps(d, separators=(",", ":"), default=str).encode("utf-8"))
    if size > MAX_ARTIFACT_BYTES:
        raise ArtifactValidationError(
            f"{kind}: revision is {size // 1024} KB; the limit is {MAX_ARTIFACT_BYTES // 1024} KB"
        )
    return _NORMALIZERS[kind](d)


def empty_content(kind: str) -> dict:
    """Starter content_json for a new artifact of ``kind`` (used when the client sends none)."""
    kind = coerce_kind(kind)
    if kind == MERMAID:
        return {"source": "flowchart TD\n  A[Start] --> B{Decision}\n  B -->|Yes| C[Do it]\n  B -->|No| D[Skip]\n"}
    if kind == DATAMODEL:
        return {
            "source": (
                "model User {\n  id    String @id @default(uuid())\n  email String @unique\n"
                "  name  String?\n  posts Post[]\n}\n\n"
                "model Post {\n  id       String @id @default(uuid())\n  title    String\n"
                "  author   User   @relation(fields: [authorId], references: [id])\n"
                "  authorId String\n}\n"
            ),
            "layout": {},
        }
    if kind == MOCKUP:
        return {
            "html": (
                "<!doctype html>\n<html><head><meta charset=\"utf-8\"><style>body{font-family:system-ui;"
                "margin:0;padding:32px}</style></head>\n<body>\n  <h1>New mockup</h1>\n"
                "  <p>Describe the screen, or ask an agent to draft it.</p>\n</body></html>\n"
            )
        }
    if kind == EXCALIDRAW:
        return {"elements": [], "appState": {}, "files": {}}
    return {"type": "doc", "content": []}
