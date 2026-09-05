"""Entity-resolution dedup — SUGGEST near-duplicate glossary terms for human confirmation (atlas #636,
first slice of #629). Detection only; nothing is merged.

Pipeline: cheap lexical BLOCKING generates candidate pairs (an acronym vs its expansion — OMS ↔ Order
Management System; one label contained in the other; high token overlap) so we never LLM the full O(n²);
then an LLM ADJUDICATES each candidate ("same domain concept, or merely related?") and we return the
confirmed merges with a canonical label + confidence + shared-doc evidence. The actual merge (persisted so
it survives the 6h reconcile, gated by a human via a dedup_merge proposal) is slice 2.
"""
from __future__ import annotations

import asyncio
import itertools
import json
import re
from collections import defaultdict
from typing import Dict, List, Tuple

from .config import config
from . import graph_store
from .scoring import band

_STOP = {"the", "a", "an", "of", "and", "for", "to", "in", "on", "with", "by", "or"}
_MAX_CANDIDATES = 300          # cap LLM work regardless of glossary size
_MIN_CONFIDENCE = 0.8   # precision-first (atlas #673); Atlas passes the resolved policy floor anyway
_BATCH = 15


def _tokens(s: str) -> List[str]:
    return [t for t in re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).split() if t]


def _norm_label(s: str) -> str:
    """Aggressive normalize for the identical-label guard: lower + drop all non-alphanumeric. So
    'MCP'=='MCP' and 'human-gated'=='human gated' collapse, but 'Credit Card' != 'Credit Cards' and
    'idempotency key' != 'idempotency keys' stay distinct (real singular/plural pairs)."""
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


def _acronym(tokens: List[str]) -> str:
    return "".join(t[0] for t in tokens if t and t not in _STOP)


def candidate_pairs(terms: List[tuple], jaccard: float = 0.5, acronym: bool = True,
                    containment: bool = True) -> List[Tuple[str, str]]:
    """Blocking → candidate (id_a, id_b) pairs worth adjudicating. terms: (id, label, docs). The recall
    knobs (Jaccard threshold + acronym/containment toggles) are workspace/repo-configurable (atlas #638) —
    higher recall finds more candidates but costs more LLM adjudication; they default to the original
    behaviour."""
    lab: Dict[str, Tuple[str, List[str]]] = {tid: (label, _tokens(label)) for tid, label, _ in terms}
    cands: set = set()
    by_token: Dict[str, list] = defaultdict(list)
    acro: Dict[str, list] = defaultdict(list)
    shorts: List[str] = []

    for tid, (label, toks) in lab.items():
        for t in toks:
            if len(t) >= 3 and t not in _STOP:
                by_token[t].append(tid)
        if len([t for t in toks if t not in _STOP]) >= 2:
            acro[_acronym(toks)].append(tid)
        letters = "".join(c for c in label.lower() if c.isalpha())
        if 2 <= len(letters) <= 6 and label.isupper():
            shorts.append(tid)

    # acronym block: a short all-caps term whose letters match a multi-word term's acronym
    if acronym:
        for tid in shorts:
            letters = "".join(c for c in lab[tid][0].lower() if c.isalpha())
            for other in acro.get(letters, []):
                if other != tid:
                    cands.add(frozenset((tid, other)))

    # token blocks: containment or high Jaccard within a shared significant token
    for _tok, tids in by_token.items():
        uniq = list(dict.fromkeys(tids))
        if len(uniq) > 40:            # skip pathological blocks (generic tokens)
            continue
        for a, b in itertools.combinations(uniq, 2):
            la, ta = lab[a]
            lb, tb = lab[b]
            sa, sb = set(ta), set(tb)
            jac = len(sa & sb) / max(1, len(sa | sb))
            contained = containment and (la.lower() in lb.lower() or lb.lower() in la.lower())
            if contained or jac >= jaccard:
                cands.add(frozenset((a, b)))

    # Drop identical-label pairs — two distinct nodes with the SAME label are a duplicate-node artifact
    # (e.g. stale/pre-reconcile data), not a useful human review ("MCP → MCP" carries no decision). A
    # real singular/plural or acronym pair has different normalized labels and is kept (atlas #683).
    out: List[Tuple[str, str]] = []
    for p in cands:
        a, b = tuple(p)
        if _norm_label(lab[a][0]) != _norm_label(lab[b][0]):
            out.append((a, b))
    return out[:_MAX_CANDIDATES]


_ADJ_SYSTEM = (
    "You decide whether two glossary terms name the SAME domain concept — an acronym and its expansion "
    "(OMS = Order Management System), or a true synonym — NOT merely related terms (e.g. 'API' and 'API "
    "Gateway' are related, NOT the same; 'Order' and 'Order Item' are related, NOT the same). Return STRICT "
    'JSON: {"pairs":[{"i":<index>,"same":true|false,"canonical":"<the clearer/fuller label>","confidence":0.0-1.0}]}. '
    "PRECISION MATTERS MORE THAN RECALL: only same=true when the two are genuinely INTERCHANGEABLE in every "
    "context. When in doubt, or if they are merely related / a broader-vs-narrower or part-of pair, return "
    "same=false. Reserve confidence >0.85 for unmistakable acronym/synonym pairs. Judge every pair."
)


async def _adjudicate(pairs_labels: List[Tuple[str, str]]) -> Dict[int, dict]:
    """LLM verdicts keyed by pair index. Batched + concurrent; fail-open (a failed batch → no verdicts)."""
    from openai import AsyncOpenAI

    client = AsyncOpenAI(api_key=config.OPENAI_API_KEY, base_url=config.OPENAI_BASE_URL)
    sem = asyncio.Semaphore(6)

    async def _batch(offset: int, batch: List[Tuple[str, str]]) -> List[Tuple[int, dict]]:
        payload = [{"i": i, "a": a, "b": b} for i, (a, b) in enumerate(batch)]
        async with sem:
            try:
                resp = await client.chat.completions.create(
                    model=config.OPENAI_EXTRACT_MODEL,
                    messages=[{"role": "system", "content": _ADJ_SYSTEM},
                              {"role": "user", "content": json.dumps(payload)}],
                    response_format={"type": "json_object"}, temperature=0)
                data = json.loads(resp.choices[0].message.content or "{}")
                rows = data.get("pairs") if isinstance(data, dict) else data
                out = []
                for x in (rows or []):
                    try:
                        out.append((offset + int(x["i"]), x))
                    except Exception:
                        continue
                return out
            except Exception:
                return []

    chunks = [(i, pairs_labels[i:i + _BATCH]) for i in range(0, len(pairs_labels), _BATCH)]
    results = await asyncio.gather(*[_batch(off, b) for off, b in chunks])
    verdicts: Dict[int, dict] = {}
    for res in results:
        for idx, v in res:
            verdicts[idx] = v
    return verdicts


async def suggest(namespace: str, min_docs: int = 2, limit: int = 50, confidence_floor: float = _MIN_CONFIDENCE,
                  jaccard: float = 0.5, acronym: bool = True, containment: bool = True,
                  band_high: float = 0.85) -> List[dict]:
    """Suggested glossary merges for a tenant: [{a, b, canonical, confidence, shared_docs}], best first.
    The policy knobs (`confidence_floor` below which a suggestion is dropped, the `jaccard`/`acronym`/
    `containment` recall controls, and the `band_high` cut-off) are the resolved workspace/repo policy
    (atlas #638); all default to the original constants."""
    terms = graph_store.list_terms(namespace, min_docs=min_docs, limit=1500)
    if len(terms) < 2:
        return []
    pairs = candidate_pairs(terms, jaccard=jaccard, acronym=acronym, containment=containment)
    if not pairs:
        return []
    labels = {tid: label for tid, label, _ in terms}
    docs = {tid: d for tid, _, d in terms}
    verdicts = await _adjudicate([(labels[a], labels[b]) for a, b in pairs])

    out: List[dict] = []
    for idx, (a, b) in enumerate(pairs):
        v = verdicts.get(idx)
        if not v or not v.get("same") or float(v.get("confidence") or 0) < confidence_floor:
            continue
        la, lb = labels[a], labels[b]
        canonical = (v.get("canonical") or (la if len(la) >= len(lb) else lb)).strip()
        conf = round(float(v["confidence"]), 2)
        out.append({
            "a": {"id": a, "label": la, "docs": docs[a]},
            "b": {"id": b, "label": lb, "docs": docs[b]},
            "canonical": canonical,
            "confidence": conf,
            "band": band(conf, floor=confidence_floor, high=band_high),
            "shared_docs": graph_store.shared_mention_docs(namespace, a, b),
        })
    out.sort(key=lambda s: (-s["confidence"], -s["shared_docs"]))
    return out[:limit]


async def rkg_suggest(namespace: str, limit: int = 50, confidence_floor: float = _MIN_CONFIDENCE,
                      jaccard: float = 0.6, acronym: bool = True, containment: bool = True,
                      band_high: float = 0.85) -> List[dict]:
    """Duplicate-entity suggestions over the RICH graph (atlas #674) — same lexical-blocking + LLM
    adjudication as `suggest`, but sourced from rich Entity nodes (no doc-mention evidence). Returns
    [{a, b, canonical, confidence, band}], best first."""
    terms = graph_store.rkg_list_entities(namespace, limit=1500)
    if len(terms) < 2:
        return []
    pairs = candidate_pairs(terms, jaccard=jaccard, acronym=acronym, containment=containment)
    if not pairs:
        return []
    labels = {tid: label for tid, label, _ in terms}
    verdicts = await _adjudicate([(labels[a], labels[b]) for a, b in pairs])
    out: List[dict] = []
    for idx, (a, b) in enumerate(pairs):
        v = verdicts.get(idx)
        if not v or not v.get("same") or float(v.get("confidence") or 0) < confidence_floor:
            continue
        la, lb = labels[a], labels[b]
        canonical = (v.get("canonical") or (la if len(la) >= len(lb) else lb)).strip()
        conf = round(float(v["confidence"]), 2)
        out.append({"a": {"id": a, "label": la}, "b": {"id": b, "label": lb},
                    "canonical": canonical, "confidence": conf,
                    "band": band(conf, floor=confidence_floor, high=band_high)})
    out.sort(key=lambda s: -s["confidence"])
    return out[:limit]
