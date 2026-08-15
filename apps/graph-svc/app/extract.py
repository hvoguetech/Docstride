"""LLM term extraction (atlas #626/#627) — OpenAI-compatible, glossary-oriented, CONCURRENT.

Extracts the distinct domain terms/concepts/systems/entities a spec defines or uses (not generic NER).
Async + bounded-concurrent so a batch of docs finishes in ~one call latency instead of N sequential
calls (that sequential blocking took the service down in #621). Point OPENAI_BASE_URL at the LiteLLM
proxy for spend tracking (#627); deterministic normalized-slug dedup converges the same term to one node.
"""
from __future__ import annotations

import asyncio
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

_MAX_CONCURRENCY = 8


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower().strip()).strip("-")[:60]


async def _terms_for(client, sem: asyncio.Semaphore, text: str) -> List[str]:
    async with sem:
        try:
            resp = await client.chat.completions.create(
                model=config.OPENAI_EXTRACT_MODEL,
                messages=[{"role": "system", "content": _PROMPT},
                          {"role": "user", "content": text[:12000]}],
                response_format={"type": "json_object"},
                temperature=0,
            )
            data = json.loads(resp.choices[0].message.content or "{}")
            return [t for t in data.get("terms", []) if isinstance(t, str)]
        except Exception:
            return []


async def extract_terms_async(namespace: str, documents: List[dict]) -> Tuple[List[dict], List[dict], List[tuple]]:
    """Returns (term_nodes, mention_edges, shared_terms). Docs are processed concurrently."""
    from openai import AsyncOpenAI

    docs = [(str(d.get("id") or ""), str(d.get("text") or "")) for d in documents]
    docs = [(i, t) for i, t in docs if i and t.strip()]
    client = AsyncOpenAI(api_key=config.OPENAI_API_KEY, base_url=config.OPENAI_BASE_URL)
    sem = asyncio.Semaphore(_MAX_CONCURRENCY)
    per_doc_labels = await asyncio.gather(*[_terms_for(client, sem, t) for _, t in docs])

    terms: Dict[str, str] = {}
    mentions: List[dict] = []
    per_term_docs: Dict[str, set] = {}
    for (did, _), labels in zip(docs, per_doc_labels):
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
