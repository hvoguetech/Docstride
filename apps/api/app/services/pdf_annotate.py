"""Burn PDF overlay annotations into a flattened copy (DMS content-capture: PDF manager).

Takes the original PDF bytes + the stored overlay annotations and returns NEW PDF bytes with the
annotations drawn permanently into each page's content stream (flattened), leaving the original
untouched. Coordinates arrive normalized to the page (0..1, origin top-left); reportlab draws in
PDF space (origin bottom-left), so we flip Y here.

Annotation kinds: 'highlight' (translucent filled rect), 'note'/'text' (a small colored marker +
the wrapped body text).
"""

from __future__ import annotations

import io
from typing import Iterable

from reportlab.lib.colors import HexColor
from reportlab.pdfgen import canvas

DEFAULT_COLOR = "#f6c343"


def _hex(color: str | None):
    try:
        return HexColor(color) if color else HexColor(DEFAULT_COLOR)
    except Exception:
        return HexColor(DEFAULT_COLOR)


def _wrap(text: str, max_chars: int) -> list[str]:
    """Naive word-wrap into lines of at most ``max_chars`` characters."""
    max_chars = max(8, max_chars)
    lines: list[str] = []
    for para in (text or "").splitlines() or [""]:
        cur = ""
        for word in para.split(" "):
            if not cur:
                cur = word
            elif len(cur) + 1 + len(word) <= max_chars:
                cur = f"{cur} {word}"
            else:
                lines.append(cur)
                cur = word
        lines.append(cur)
    return lines[:12]  # cap so a huge note can't run off the page


def _draw_page_overlay(pw: float, ph: float, anns: list[dict]) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(pw, ph))
    for a in anns:
        col = _hex(a.get("color"))
        x = float(a.get("x") or 0.0) * pw
        w = max(0.0, float(a.get("w") or 0.0)) * pw
        h = max(0.0, float(a.get("h") or 0.0)) * ph
        # Flip Y: normalized y is distance from the TOP; reportlab y0 is the bottom edge.
        y0 = ph - (float(a.get("y") or 0.0) * ph) - h
        atype = (a.get("type") or "note").lower()
        body = (a.get("body") or "").strip()

        if atype == "highlight":
            c.saveState()
            c.setFillAlpha(0.35)
            c.setFillColor(col)
            c.rect(x, y0, w or 8, h or 12, fill=1, stroke=0)
            c.restoreState()
        else:  # note / text — marker + wrapped body
            top = y0 + h  # top edge of the rect in PDF space
            c.saveState()
            c.setFillColor(col)
            c.rect(x, top - 10, 10, 10, fill=1, stroke=0)  # small square marker
            c.restoreState()
            if body:
                font_size = 9
                c.setFont("Helvetica", font_size)
                c.setFillColor(HexColor("#111827"))
                text_w = max(w, 120)
                max_chars = int(text_w / (font_size * 0.5))
                ty = top - 12
                for line in _wrap(body, max_chars):
                    ty -= font_size + 2
                    c.drawString(x + 14, ty, line)
    c.showPage()
    c.save()
    return buf.getvalue()


def burn_in(src_pdf: bytes, annotations: Iterable[dict]) -> bytes:
    """Return a flattened copy of ``src_pdf`` with ``annotations`` drawn in.

    ``annotations`` is an iterable of dicts: {page, type, x, y, w, h, color, body}. Page rotation
    is not compensated (v1 assumes unrotated pages)."""
    from pypdf import PdfReader, PdfWriter

    reader = PdfReader(io.BytesIO(src_pdf))
    writer = PdfWriter()

    by_page: dict[int, list[dict]] = {}
    for a in annotations:
        by_page.setdefault(int(a.get("page") or 0), []).append(a)

    for idx, page in enumerate(reader.pages):
        anns = by_page.get(idx)
        if anns:
            box = page.mediabox
            pw, ph = float(box.width), float(box.height)
            overlay_bytes = _draw_page_overlay(pw, ph, anns)
            overlay_page = PdfReader(io.BytesIO(overlay_bytes)).pages[0]
            page.merge_page(overlay_page)
        writer.add_page(page)

    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()
