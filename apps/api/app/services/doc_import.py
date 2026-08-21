"""Parse an uploaded file's text so it can be imported as a spec Document.

Text-extraction only — no layout/table fidelity, no OCR for scanned PDFs. The heavy
parsers (pypdf, python-docx) are imported LAZILY so `.md`/`.html`/`.txt` imports keep
working even if those optional deps aren't installed; a missing parser raises a clear
DocImportError instead of crashing the module import.
"""
from __future__ import annotations

import io
import os
import re
from html.parser import HTMLParser


class DocImportError(ValueError):
    """A file could not be parsed into spec text (unsupported type / missing parser / empty)."""


_MARKDOWN_EXTS = {".md", ".markdown", ".txt"}
_HTML_EXTS = {".html", ".htm"}
_PDF_EXTS = {".pdf"}
_DOCX_EXTS = {".docx"}
_DOC_EXTS = {".doc"}  # legacy binary Word — no pure-python parser; unsupported

# Advertised to the UI's file picker.
SUPPORTED_EXTS = sorted(_MARKDOWN_EXTS | _HTML_EXTS | _PDF_EXTS | _DOCX_EXTS)


class _HTMLTextExtractor(HTMLParser):
    """Minimal HTML → text: keep text, turn block tags into line breaks, drop script/style,
    emit lightweight markdown for headings and list items."""

    _BLOCK = {"p", "div", "section", "article", "header", "footer", "ul", "ol",
              "table", "tr", "blockquote", "br"}
    _HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
    _SKIP = {"script", "style", "head", "noscript"}

    def __init__(self) -> None:
        super().__init__()
        self._parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in self._SKIP:
            self._skip_depth += 1
        elif tag in self._HEADINGS:
            self._parts.append("\n\n" + "#" * int(tag[1]) + " ")
        elif tag == "li":
            self._parts.append("\n- ")
        elif tag in self._BLOCK:
            self._parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self._SKIP and self._skip_depth > 0:
            self._skip_depth -= 1
        elif tag in self._HEADINGS or tag in {"p", "div", "section", "article",
                                              "table", "blockquote"}:
            self._parts.append("\n")

    def handle_data(self, data):
        if self._skip_depth == 0:
            self._parts.append(data)

    def text(self) -> str:
        raw = "".join(self._parts)
        raw = re.sub(r"[ \t]+\n", "\n", raw)
        raw = re.sub(r"\n{3,}", "\n\n", raw)
        return raw.strip()


def _title_from_filename(filename: str) -> str:
    base = os.path.basename(filename or "").rsplit(".", 1)[0]
    base = base.replace("_", " ").replace("-", " ").strip()
    return base or "Imported document"


def _first_heading(md: str) -> str | None:
    for line in md.splitlines():
        s = line.strip()
        if s.startswith("#"):
            return s.lstrip("#").strip() or None
    return None


def _parse_pdf(content: bytes) -> str:
    try:
        from pypdf import PdfReader  # lazy: optional dep
    except Exception as e:  # pragma: no cover
        raise DocImportError(
            "PDF import isn't available on this server (pypdf not installed)."
        ) from e
    try:
        reader = PdfReader(io.BytesIO(content))
        pages = [(p.extract_text() or "") for p in reader.pages]
    except Exception as e:
        raise DocImportError(f"Could not read the PDF: {e}") from e
    text = "\n\n".join(t.strip() for t in pages if t and t.strip())
    if not text.strip():
        raise DocImportError(
            "No extractable text in this PDF — it may be scanned images (OCR isn't supported)."
        )
    return text


def _parse_docx(content: bytes) -> str:
    try:
        import docx  # python-docx, lazy: optional dep
    except Exception as e:  # pragma: no cover
        raise DocImportError(
            "Word (.docx) import isn't available on this server (python-docx not installed)."
        ) from e
    try:
        document = docx.Document(io.BytesIO(content))
    except Exception as e:
        raise DocImportError(f"Could not read the .docx file: {e}") from e
    lines: list[str] = []
    for para in document.paragraphs:
        txt = (para.text or "").strip()
        style = (getattr(para.style, "name", "") or "").lower()
        if txt and style.startswith("heading"):
            digits = "".join(ch for ch in style if ch.isdigit())
            level = min(int(digits), 6) if digits else 2
            lines.append("\n" + "#" * level + " " + txt)
        else:
            lines.append(txt)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _parse_via_service(filename: str, content: bytes, content_type: str | None) -> str | None:
    """Route a PDF/Word upload to the Docling parse-svc (atlas #648) for high-fidelity markdown when it's
    configured. Returns the markdown, or ``None`` to fall back to the in-process parser below — the service
    being unset, unreachable, or DECLINING the file (415/413/5xx) all fall back, so parsing never hard-fails
    on the service. Kept dependency-light + lazy so `.md`/`.txt` imports don't pull settings/httpx."""
    try:
        from ..core.config import settings
        base = getattr(settings, "PARSE_SVC_URL", None)
        if not base:
            return None
        import httpx
        with httpx.Client(timeout=120.0) as client:
            resp = client.post(
                base.rstrip("/") + "/parse",
                headers={"X-Internal-Token": getattr(settings, "PARSE_SVC_TOKEN", None) or ""},
                files={"file": (filename or "upload", content,
                                content_type or "application/octet-stream")},
            )
        if resp.status_code != 200:
            return None
        md = (resp.json().get("markdown") or "").strip()
        return md or None
    except Exception:  # unreachable / timeout / bad response → fall back to local parsing
        return None


def parse_to_markdown(filename: str, content: bytes,
                      content_type: str | None = None) -> tuple[str, str]:
    """Parse a parseable upload into (title, markdown_text).

    Raises DocImportError for unsupported types, empty content, scanned PDFs, or when
    an optional parser dependency is unavailable.
    """
    ext = ("." + filename.rsplit(".", 1)[-1].lower()) if "." in (filename or "") else ""

    if ext in _DOC_EXTS:
        raise DocImportError(
            "Legacy .doc files aren't supported — convert to .docx (or export as PDF/Markdown)."
        )

    if ext in _MARKDOWN_EXTS:
        md = content.decode("utf-8", errors="replace")
    elif ext in _HTML_EXTS:
        parser = _HTMLTextExtractor()
        parser.feed(content.decode("utf-8", errors="replace"))
        md = parser.text()
    elif ext in _PDF_EXTS:
        md = _parse_via_service(filename, content, content_type) or _parse_pdf(content)
    elif ext in _DOCX_EXTS:
        md = _parse_via_service(filename, content, content_type) or _parse_docx(content)
    else:
        raise DocImportError(
            f"Unsupported file type '{ext or filename}'. Supported: {', '.join(SUPPORTED_EXTS)}."
        )

    md = (md or "").strip()
    if not md:
        raise DocImportError("The file appears to be empty — nothing to import.")

    title = (_first_heading(md) or _title_from_filename(filename))[:255]
    return title, md
