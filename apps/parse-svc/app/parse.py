"""Docling-backed document parsing (atlas #648) — PDF/Word → high-fidelity markdown.

Docling preserves headings, tables, and reading order (unlike the pypdf/python-docx text-only fallback in
Atlas's ``doc_import``). OCR is intentionally OFF in this first cut — a scanned/image-only PDF yields no
text and we surface that clearly rather than silently importing an empty doc (OCR is a follow-up).

Docling is imported LAZILY inside :func:`to_markdown` so ``/health`` stays up even while models load, and an
import/parse failure returns a clean error instead of crashing the worker. The converter (and its layout
models) is built once and cached.
"""
from __future__ import annotations

import io
import os
import re


class ParseError(ValueError):
    """A document could not be parsed into markdown (unsupported / empty / no extractable text)."""


_SUPPORTED = {".pdf", ".docx", ".pptx", ".md", ".markdown", ".txt", ".html", ".htm"}

_converter = None


def _get_converter():
    """Build + cache a Docling DocumentConverter. OCR stays off; code/formula enrichment is ON by default
    (atlas #651) so code in PDFs comes out as fenced ```code blocks instead of flattened prose. First call
    may download models (pre-warmed at build)."""
    global _converter
    if _converter is None:
        from docling.document_converter import DocumentConverter, PdfFormatOption
        from docling.datamodel.base_models import InputFormat
        from docling.datamodel.pipeline_options import PdfPipelineOptions
        if config.CODE_ENRICHMENT:
            opts = PdfPipelineOptions()
            opts.do_code_enrichment = True
            opts.do_formula_enrichment = True
            _converter = DocumentConverter(
                format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=opts)})
        else:
            _converter = DocumentConverter()
    return _converter


def _ext(filename: str) -> str:
    return ("." + filename.rsplit(".", 1)[-1].lower()) if "." in (filename or "") else ""


def _first_heading(md: str) -> str | None:
    for line in md.splitlines():
        s = line.strip()
        if s.startswith("#"):
            return s.lstrip("#").strip() or None
    return None


def _title_from_filename(filename: str) -> str:
    base = os.path.basename(filename or "").rsplit(".", 1)[0].replace("_", " ").replace("-", " ").strip()
    return base or "Imported document"


def to_markdown(filename: str, content: bytes) -> tuple[str, str]:
    """Parse ``content`` (an uploaded file's bytes) into ``(title, markdown)``.

    Plain-text/markdown pass through untouched; everything else goes through Docling. Raises
    :class:`ParseError` for unsupported types, empty input, or a doc with no extractable text."""
    ext = _ext(filename)
    if ext and ext not in _SUPPORTED:
        raise ParseError(f"Unsupported file type '{ext}'. Supported: {', '.join(sorted(_SUPPORTED))}.")
    if not content:
        raise ParseError("The file appears to be empty — nothing to parse.")

    if ext in {".md", ".markdown", ".txt"}:
        md = content.decode("utf-8", errors="replace").strip()
    else:
        try:
            from docling.datamodel.base_models import DocumentStream  # lazy
            converter = _get_converter()
            source = DocumentStream(name=filename or "upload", stream=io.BytesIO(content))
            result = converter.convert(source)
            md = (result.document.export_to_markdown() or "").strip()
        except ParseError:
            raise
        except Exception as e:  # docling failure → clean error, never a 500 crash
            raise ParseError(f"Could not parse the document: {e}") from e

    md = re.sub(r"\n{3,}", "\n\n", md).strip()
    if not md:
        raise ParseError("No extractable text — the document may be scanned images (OCR isn't enabled yet).")

    title = (_first_heading(md) or _title_from_filename(filename))[:255]
    return title, md
