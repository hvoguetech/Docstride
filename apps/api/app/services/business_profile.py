"""Business/company profile research (atlas #656) — fetch a company website and LLM-summarise what the
business does, to GROUND product onboarding (understand the business → better product thesis).

Human-owned: the summary is agent-drafted here, but a person edits + saves it (accountability). The fetch
is SSRF-guarded — only public http(s) hosts; private/loopback/link-local/reserved addresses are refused.
Website-only for the MVP (open-web company research is a follow-up).
"""
from __future__ import annotations

import ipaddress
import logging
import socket
from urllib.parse import urlparse

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


class BusinessProfileError(ValueError):
    """The website couldn't be researched (bad/blocked URL, unreachable, no LLM, empty)."""


_SYSTEM = (
    "You research a company from its website text and write a tight briefing for a product team. In "
    "10–20 lines cover: what the company does, who its customers are, the market/industry it plays in, its "
    "business model, and any notable products. Be factual and concise; if the page is thin or ambiguous, "
    "say what's unclear rather than inventing. Output plain prose only — no preamble, no headings."
)


def _validate_url(raw: str) -> str:
    """Normalise + SSRF-guard a user-supplied website URL. Returns the safe URL or raises."""
    raw = (raw or "").strip()
    u = urlparse(raw if "://" in raw else f"https://{raw}")
    if u.scheme not in ("http", "https"):
        raise BusinessProfileError("Enter an http(s) website URL.")
    host = u.hostname
    if not host:
        raise BusinessProfileError("That doesn't look like a valid URL.")
    try:
        infos = socket.getaddrinfo(host, None)
    except Exception:
        raise BusinessProfileError("Couldn't resolve that website's host.")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved
                or ip.is_multicast or ip.is_unspecified):
            raise BusinessProfileError("That URL isn't allowed.")
    return u.geturl()


def _fetch_text(url: str, limit: int = 20000) -> str:
    import httpx
    from .doc_import import _HTMLTextExtractor

    try:
        with httpx.Client(timeout=15.0, follow_redirects=True, max_redirects=5,
                          headers={"User-Agent": "AtlasBot/1.0 (+product-onboarding)"}) as client:
            r = client.get(url)
            r.raise_for_status()
    except Exception as e:
        raise BusinessProfileError(f"Couldn't fetch the website: {e}") from e
    body = r.text or ""
    if "html" in (r.headers.get("content-type", "").lower()) or body.lstrip().startswith("<"):
        p = _HTMLTextExtractor(); p.feed(body); text = p.text()
    else:
        text = body
    text = text.strip()
    if not text:
        raise BusinessProfileError("No readable text on that page.")
    return text[:limit]


def research(db: Session, workspace_id, website: str) -> str:
    """Fetch ``website`` + summarise the business (10–20 lines). Returns the draft summary text; the
    caller (a human) reviews + saves it. Raises BusinessProfileError on any failure."""
    from . import ai_stage_resolver, llm
    from ..models.workspace import Workspace

    url = _validate_url(website)
    text = _fetch_text(url)
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    creds = ai_stage_resolver.effective_creds(db, workspace_id, "business_research")
    if not creds.available or not creds.api_key:
        creds = ai_stage_resolver.effective_creds(db, workspace_id, "spec_writer")
    if not creds.available or not creds.api_key:
        raise BusinessProfileError("No LLM key is configured for this workspace.")
    out = llm.call_llm(
        _SYSTEM, f"Website: {url}\n\nPage text:\n{text}",
        model=creds.model, api_key=creds.api_key, stage="business_research",
        workspace_slug=(ws.slug if ws else None))
    out = (out or "").strip()
    if not out:
        raise BusinessProfileError("The summariser returned nothing.")
    return out


_GLOSSARY_SYSTEM = (
    "From a company business summary, extract the KEY DOMAIN TERMS a product team should share a "
    "definition for — company/product names, customer segments, market/industry terms, and any distinctive "
    "jargon. For each, write a one-sentence definition grounded in the summary. Return STRICT JSON: "
    '{"terms":[{"term":"","definition":""}]}. 5–15 terms; skip generic words; no prose, no code fences.'
)


def extract_glossary_terms(db: Session, workspace_id, summary: str) -> list[dict]:
    """LLM-extract [{term, definition}] from a confirmed business summary (atlas #657). Best-effort:
    returns [] on a parse hiccup; raises BusinessProfileError only when no LLM is configured."""
    import json
    import re

    from . import ai_stage_resolver, llm

    text = (summary or "").strip()
    if not text:
        return []
    creds = ai_stage_resolver.effective_creds(db, workspace_id, "business_research")
    if not creds.available or not creds.api_key:
        creds = ai_stage_resolver.effective_creds(db, workspace_id, "spec_writer")
    if not creds.available or not creds.api_key:
        raise BusinessProfileError("No LLM key is configured for this workspace.")
    out = llm.call_llm(_GLOSSARY_SYSTEM, text[:8000], model=creds.model, api_key=creds.api_key,
                       stage="business_research") or ""
    m = re.search(r"\{.*\}", out, re.S)
    if not m:
        return []
    try:
        data = json.loads(m.group(0))
    except Exception:
        return []
    terms: list[dict] = []
    for t in (data.get("terms") or []):
        term = str(t.get("term") or "").strip()
        dfn = str(t.get("definition") or "").strip()
        if term and dfn:
            terms.append({"term": term[:200], "definition": dfn})
    return terms[:20]
