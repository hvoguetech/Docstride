"""AI document parsing (atlas #652) — Claude reads a PDF directly (layout + OCR) → clean markdown.

The alternative to Docling for PDFs a layout model struggles with (scanned, complex, multi-column). Routed
through the LiteLLM proxy (spend-tracked, per-workspace key) via ``ai_stage_resolver`` + ``llm.call_llm_document``.
The prompt insists on FAITHFUL conversion — code reproduced exactly in fenced blocks, no edits/omissions —
but note (see #651): an LLM can still alter code; the original .md/.docx remains the highest-fidelity path.
"""
from __future__ import annotations

import logging
import os
import re

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

_SYSTEM = (
    "You convert an uploaded document into clean GitHub-Flavored Markdown, faithfully. Preserve structure: "
    "headings, lists, and tables (as markdown tables). Reproduce any CODE EXACTLY inside fenced ``` blocks "
    "with a language hint when obvious — never rename identifiers, fix, reflow, or summarise code. Do not add "
    "commentary and do not omit content. Output ONLY the markdown, with no surrounding prose or fence."
)
_INSTRUCTION = "Convert this document to clean, faithful Markdown following the system instructions."


class DocParseError(ValueError):
    """The AI parser couldn't produce markdown (unconfigured / empty / provider error)."""


def _first_heading(md: str):
    for line in md.splitlines():
        s = line.strip()
        if s.startswith("#"):
            return s.lstrip("#").strip() or None
    return None


def _title_from_filename(name: str) -> str:
    base = os.path.basename(name or "").rsplit(".", 1)[0].replace("_", " ").replace("-", " ").strip()
    return base or "Imported document"


def _unwrap(md: str) -> str:
    """Strip a whole-document ```markdown … ``` wrapper the model sometimes adds (without touching real
    inner code fences)."""
    s = md.strip()
    lines = s.splitlines()
    if lines and re.fullmatch(r"```(markdown|md)?", lines[0].strip()) and lines[-1].strip() == "```":
        return "\n".join(lines[1:-1]).strip()
    return s


def parse_pdf_to_markdown(db: Session, workspace_id, content: bytes, filename: str) -> tuple[str, str]:
    """PDF bytes → (title, markdown) via the workspace's Claude creds. Raises DocParseError on any failure
    so the caller (the parse task) can fall back to Docling."""
    from . import ai_stage_resolver, llm
    from ..models.workspace import Workspace

    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    # First-class 'doc_parse' AI stage (#652) — its own model in AI Settings; inherits the workspace's
    # Anthropic key from the provider slot. Fall back to spec_writer's creds if doc_parse is unresolvable
    # (both share the Anthropic key), so nothing breaks for workspaces that never touch the new stage.
    creds = ai_stage_resolver.effective_creds(db, workspace_id, "doc_parse")
    if not creds.available or not creds.api_key:
        creds = ai_stage_resolver.effective_creds(db, workspace_id, "spec_writer")
    if not creds.available or not creds.api_key:
        raise DocParseError("AI parser isn't configured for this workspace (no LLM key).")
    try:
        md = llm.call_llm_document(
            _SYSTEM, _INSTRUCTION, document=content, media_type="application/pdf",
            model=creds.model, api_key=creds.api_key, stage="doc_parse",
            workspace_slug=(ws.slug if ws else None), max_tokens=8192)
    except Exception as e:  # provider / proxy error
        raise DocParseError(f"AI parse failed: {e}") from e
    md = _unwrap(md or "")
    if not md.strip():
        raise DocParseError("AI parser returned no content.")
    title = (_first_heading(md) or _title_from_filename(filename))[:255]
    return title, md
