"""Conflict surfacing — flag glossary terms DEFINED DIVERGENTLY across documents (atlas #639, part of
#629). Sibling of dedup.py: dedup asks "two labels, one concept?"; conflict asks "one term, two meanings?"

Pipeline (mirrors dedup): cheap candidate generation (a term the glossary says spans ≥2 docs, whose label
actually appears in ≥2 of the supplied doc texts) → per-doc definition snippets → LLM ADJUDICATION ("do
these documents use the term consistently, or divergently?") → confidence-scored + banded conflict
findings. Detection only — a human reconciles the definitions (resolution is a follow-on, like dedup #637).
"""
from __future__ import annotations

import asyncio
import json
from typing import Dict, List, Tuple

from .config import config
from . import graph_store
from .scoring import band

_MAX_TERMS = 120          # cap LLM work regardless of glossary size
_SNIPPET = 240            # chars of context captured around each occurrence
_BATCH = 8
_MIN_CONFIDENCE = 0.8   # precision-first (atlas #673); Atlas passes the resolved policy floor anyway


def _snippet(text: str, label: str, width: int = _SNIPPET) -> str:
    """A window around the first case-insensitive occurrence of `label` in `text` (its local definition/
    usage), or "" if the label isn't present."""
    low = text.lower()
    i = low.find(label.lower())
    if i < 0:
        return ""
    start = max(0, i - width // 2)
    end = min(len(text), i + len(label) + width // 2)
    return text[start:end].strip()


def term_doc_snippets(terms: List[tuple], documents: List[dict]) -> List[dict]:
    """For each glossary term, the definition snippet from every doc that mentions it — keeping only terms
    present in ≥2 docs (a definition can only *conflict* if multiple docs talk about it). terms:
    (id, label, docs); documents: [{id, text}]. → [{term_id, label, defs:[{doc, snippet}]}]."""
    docs = [(str(d.get("id") or ""), str(d.get("text") or "")) for d in documents]
    docs = [(i, t) for i, t in docs if i and t.strip()]
    out: List[dict] = []
    for tid, label, _ in terms:
        if not label or len(label) < 2:
            continue
        defs = []
        for did, text in docs:
            sn = _snippet(text, label)
            if sn:
                defs.append({"doc": did, "snippet": sn})
        if len(defs) >= 2:
            out.append({"term_id": tid, "label": label, "defs": defs})
    return out[:_MAX_TERMS]


_ADJ_SYSTEM = (
    "For each glossary TERM you get several excerpts — one per source document — that mention or define it. "
    "Decide whether the documents use the term CONSISTENTLY (same meaning) or DIVERGENTLY (materially "
    "different or contradictory definitions a reader would have to reconcile). Ignore trivial wording "
    "differences, mere elaboration, different levels of detail, or one doc simply not defining it. Return "
    'STRICT JSON: {"items":[{"i":<index>,"conflict":true|false,"confidence":0.0-1.0,'
    '"summary":"<one line naming the divergence>"}]}. '
    "PRECISION MATTERS MORE THAN RECALL: conflict=true ONLY for a genuine, material semantic contradiction. "
    "When in doubt, return conflict=false. Reserve confidence >0.85 for clear contradictions. Judge every item."
)


async def _adjudicate(items: List[dict]) -> Dict[int, dict]:
    """LLM verdicts keyed by item index. Batched + concurrent; fail-open (a failed batch → no verdicts)."""
    from openai import AsyncOpenAI

    client = AsyncOpenAI(api_key=config.OPENAI_API_KEY, base_url=config.OPENAI_BASE_URL)
    sem = asyncio.Semaphore(6)

    async def _batch(offset: int, batch: List[dict]) -> List[Tuple[int, dict]]:
        payload = [{"i": i, "term": it["label"], "excerpts": it["defs"]} for i, it in enumerate(batch)]
        async with sem:
            try:
                resp = await client.chat.completions.create(
                    model=config.OPENAI_EXTRACT_MODEL,
                    messages=[{"role": "system", "content": _ADJ_SYSTEM},
                              {"role": "user", "content": json.dumps(payload)}],
                    response_format={"type": "json_object"}, temperature=0)
                data = json.loads(resp.choices[0].message.content or "{}")
                rows = data.get("items") if isinstance(data, dict) else data
                out = []
                for x in (rows or []):
                    try:
                        out.append((offset + int(x["i"]), x))
                    except Exception:
                        continue
                return out
            except Exception:
                return []

    chunks = [(i, items[i:i + _BATCH]) for i in range(0, len(items), _BATCH)]
    results = await asyncio.gather(*[_batch(off, [{"label": c["label"], "defs": [d["snippet"] for d in c["defs"]]}
                                                  for c in b]) for off, b in chunks])
    verdicts: Dict[int, dict] = {}
    for res in results:
        for idx, v in res:
            verdicts[idx] = v
    return verdicts


async def suggest(namespace: str, documents: List[dict], min_docs: int = 2, limit: int = 50,
                  resolved: List[str] = None, confidence_floor: float = _MIN_CONFIDENCE,
                  band_high: float = 0.85) -> List[dict]:
    """Divergently-defined glossary terms for a tenant: [{term_id, label, definitions, confidence, band,
    summary}], most-divergent first. `documents` ([{id, text}]) are the tenant's doc texts (Atlas-supplied,
    as for /extract-terms) — graph-svc doesn't persist doc text, so definitions come from these. Term ids
    in `resolved` (a human already declared the canonical definition, atlas #641) are skipped. The
    `confidence_floor` (conflict sensitivity — how sure the LLM must be before a divergence is raised) and
    the `band_high` cut-off are the resolved workspace/repo policy (atlas #638); both default to the
    original constants."""
    terms = graph_store.list_terms(namespace, min_docs=min_docs, limit=1500)
    if resolved:
        skip = set(resolved)
        terms = [t for t in terms if t[0] not in skip]
    if len(terms) < 1 or not documents:
        return []
    cand = term_doc_snippets(terms, documents)
    if not cand:
        return []
    verdicts = await _adjudicate(cand)

    out: List[dict] = []
    for idx, c in enumerate(cand):
        v = verdicts.get(idx)
        if not v or not v.get("conflict") or float(v.get("confidence") or 0) < confidence_floor:
            continue
        conf = round(float(v["confidence"]), 2)
        out.append({
            "term_id": c["term_id"], "label": c["label"],
            "definitions": [{"doc": d["doc"], "snippet": d["snippet"]} for d in c["defs"]],
            "confidence": conf, "band": band(conf, floor=confidence_floor, high=band_high),
            "summary": (v.get("summary") or "").strip(),
        })
    out.sort(key=lambda s: (-s["confidence"], -len(s["definitions"])))
    return out[:limit]
