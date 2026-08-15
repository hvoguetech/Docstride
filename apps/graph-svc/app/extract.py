"""LLM term extraction (atlas #626) — OpenAI-compatible, glossary-oriented.

Extracts the distinct domain terms/concepts/systems/entities a spec defines or uses (not generic
NER — no numbers/dates/markdown). Deterministic normalized-slug dedup so the same term across docs
converges to one node. Point OPENAI_BASE_URL at the LiteLLM proxy for spend tracking (#627).
"""
from __future__ import annotations

import json
import re
from typing import Dict, List, Tuple

from .config import config

_PROMPT = (
    "You extract a product specification's key DOMAIN TERMS: concepts, systems, components, features, "
    "and named entities that the spec defines or relies on. Rules: include multi-word terms; exclude "
    "numbers, dates, pure markdown, and generic filler words. Return STRICT JSON: "
    '{"terms": ["term1", "term2"]}. Max 40 terms.'
)


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower().strip()).strip("-")[:60]


def _client():
    from openai import OpenAI
    return OpenAI(api_key=config.OPENAI_API_KEY, base_url=config.OPENAI_BASE_URL)


def _terms_for(text: str) -> List[str]:
    client = _client()
    resp = client.chat.completions.create(
        model=config.OPENAI_EXTRACT_MODEL,
        messages=[{"role": "system", "content": _PROMPT},
                  {"role": "user", "content": text[:12000]}],
        response_format={"type": "json_object"},
        temperature=0,
    )
    raw = resp.choices[0].message.content or "{}"
    try:
        data = json.loads(raw)
        return [t for t in data.get("terms", []) if isinstance(t, str)]
    except Exception:
        return []


def extract_terms(namespace: str, documents: List[dict]) -> Tuple[List[dict], List[dict], List[tuple]]:
    """Returns (term_nodes, mention_edges, shared_terms). Skips docs that error (best-effort)."""
    terms: Dict[str, str] = {}
    mentions: List[dict] = []
    per_term_docs: Dict[str, set] = {}
    for d in documents:
        did = str(d.get("id") or "")
        text = str(d.get("text") or "")
        if not did or not text.strip():
            continue
        try:
            labels = _terms_for(text)
        except Exception:
            continue
        seen: set = set()
        for label in labels:
            label = (label or "").strip()
            sg = _slug(label)
            if len(label) < 2 or not sg:
                continue
            tid = f"{namespace}:term:{sg}"
            terms[tid] = label
            if tid not in seen:
                seen.add(tid)
                mentions.append({"doc": did, "term_id": tid})
                per_term_docs.setdefault(tid, set()).add(did)
    term_nodes = [{"id": k, "label": v} for k, v in terms.items()]
    shared = sorted(((terms[t], len(ds)) for t, ds in per_term_docs.items() if len(ds) >= 2),
                    key=lambda x: -x[1])[:15]
    return term_nodes, mentions, shared
