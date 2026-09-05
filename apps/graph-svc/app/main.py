"""graph-svc — Atlas-owned graph substrate service (atlas #626, epic #625).

Lightweight + reproducible: FastAPI + FalkorDB + an OpenAI-compatible LLM + networkx. No heavy ML tree.
Per-tenant (namespace = ws_<workspace_id>); all protected routes require the X-Internal-Token header
(service-to-service). Atlas is the only caller.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

from .config import config
from . import graph_store, extract, dedup, conflict

app = FastAPI(title="atlas-graph-svc", version="0.1.0")


def require_token(x_internal_token: Optional[str] = Header(None)) -> None:
    if not config.INTERNAL_TOKEN:
        raise HTTPException(status_code=503, detail="graph-svc not configured (GRAPH_SVC_TOKEN unset)")
    if x_internal_token != config.INTERNAL_TOKEN:
        raise HTTPException(status_code=401, detail="invalid or missing X-Internal-Token")


@app.get("/health")
def health() -> Dict[str, str]:
    return {"status": "ok", "service": "atlas-graph-svc"}


class IngestBody(BaseModel):
    namespace: str
    nodes: List[dict] = []
    edges: List[dict] = []


@app.post("/ingest", dependencies=[Depends(require_token)])
def ingest(body: IngestBody) -> Dict[str, Any]:
    if not body.namespace.strip():
        raise HTTPException(status_code=422, detail="namespace required")
    try:
        persisted = graph_store.replace_structural(body.namespace, body.nodes, body.edges)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"graph store error: {exc}")
    return {"namespace": body.namespace, "nodes": len(body.nodes),
            "edges": len(body.edges), "persisted_nodes": persisted}


class UpsertBody(BaseModel):
    namespace: str
    nodes: List[dict] = []            # authoritative upsert (MERGE + SET)
    stub_nodes: List[dict] = []       # referenced endpoints (MERGE + ON CREATE only)
    edges: List[dict] = []            # (re)created via MERGE
    prune: List[dict] = []            # [{root_id, via_rtypes, max_depth?}]
    resets: List[dict] = []           # [{id, dir, rtype, peer_ntype?}]
    delete_node_ids: List[str] = []


@app.post("/upsert", dependencies=[Depends(require_token)])
def upsert(body: UpsertBody) -> Dict[str, Any]:
    """Entity-grain partial write (atlas #631) — mutate one entity's subtree/neighborhood without a
    whole-namespace rewrite. See graph_store.upsert for the ordering contract."""
    if not body.namespace.strip():
        raise HTTPException(status_code=422, detail="namespace required")
    try:
        counts = graph_store.upsert(body.namespace, body.nodes, body.stub_nodes, body.edges,
                                    body.prune, body.resets, body.delete_node_ids)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"graph store error: {exc}")
    return {"namespace": body.namespace, **counts}


class ExtractBody(BaseModel):
    namespace: str
    documents: List[dict] = []   # [{id, text}]
    aliases: List[dict] = []     # [{from, to, label}] confirmed merges re-applied each extraction (#637)
    blocklist: List[str] = []    # term ids a human REMOVED — dropped each extraction so they don't reappear (#664)


@app.post("/extract-terms", dependencies=[Depends(require_token)])
async def extract_terms(body: ExtractBody) -> Dict[str, Any]:
    if not body.namespace.strip():
        raise HTTPException(status_code=422, detail="namespace required")
    if not config.OPENAI_API_KEY:
        raise HTTPException(status_code=503, detail="LLM not configured (OPENAI_API_KEY unset)")
    term_nodes, mentions, shared = await extract.extract_terms_async(body.namespace, body.documents)
    try:
        graph_store.merge_terms(body.namespace, term_nodes, mentions,
                                aliases=body.aliases, blocklist=body.blocklist)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"graph store error: {exc}")
    return {"namespace": body.namespace, "documents": len(body.documents),
            "terms": len(term_nodes), "mentions": len(mentions), "shared_terms": shared}


@app.get("/terms", dependencies=[Depends(require_token)])
def terms(namespace: str, min_docs: int = 1, limit: int = 2000) -> Dict[str, Any]:
    """The glossary — every Term node (id, label, doc_count), most-mentioned first (atlas #664 browse)."""
    if not namespace.strip():
        raise HTTPException(status_code=422, detail="namespace required")
    rows = graph_store.list_terms(namespace, min_docs=min_docs, limit=limit)
    return {"namespace": namespace,
            "terms": [{"term_id": r[0], "label": r[1], "doc_count": r[2]} for r in rows],
            "count": len(rows)}


class RemoveTermBody(BaseModel):
    namespace: str
    term_id: str


@app.post("/term/remove", dependencies=[Depends(require_token)])
def remove_term(body: RemoveTermBody) -> Dict[str, Any]:
    """Delete a glossary Term node from the live graph (atlas #664 human-only removal). The durable record
    is the workspace blocklist Atlas keeps + re-applies each extraction; this is the instant purge."""
    if not body.namespace.strip() or not body.term_id:
        raise HTTPException(status_code=422, detail="namespace and term_id required")
    try:
        counts = graph_store.delete_term(body.namespace, body.term_id)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"graph store error: {exc}")
    return {"namespace": body.namespace, **counts}


class MergeBody(BaseModel):
    namespace: str
    from_id: str
    into_id: str
    canonical_label: str = ""


@app.post("/merge", dependencies=[Depends(require_token)])
def merge(body: MergeBody) -> Dict[str, Any]:
    """Fold one glossary Term into another in the live tenant graph (atlas #637) — the human-confirmed
    dedup merge, applied after a `dedup_merge` proposal is accepted (detection/suggestion is
    /dedup/suggest). Repoints MENTIONS onto the canonical node and deletes the absorbed one."""
    if not body.namespace.strip() or not body.from_id or not body.into_id:
        raise HTTPException(status_code=422, detail="namespace, from_id, into_id required")
    if body.from_id == body.into_id:
        raise HTTPException(status_code=422, detail="from_id and into_id must differ")
    try:
        counts = graph_store.apply_merge(body.namespace, body.from_id, body.into_id, body.canonical_label)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"graph store error: {exc}")
    return {"namespace": body.namespace, **counts}


# ── Rich KG (atlas #671) — persist the Semantica-extracted graph per workspace + neighborhood queries ──
class RkgReplaceBody(BaseModel):
    namespace: str
    folder: str
    nodes: List[dict] = []
    edges: List[dict] = []


@app.post("/rkg/replace", dependencies=[Depends(require_token)])
def rkg_replace(body: RkgReplaceBody) -> Dict[str, Any]:
    """Replace a folder's contribution to the workspace rich graph (shared nodes, folder-tagged edges)."""
    if not body.namespace.strip() or not body.folder:
        raise HTTPException(status_code=422, detail="namespace and folder required")
    try:
        counts = graph_store.rkg_replace(body.namespace, body.folder, body.nodes, body.edges)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"graph store error: {exc}")
    return {"namespace": body.namespace, **counts}


@app.get("/rkg/neighbors", dependencies=[Depends(require_token)])
def rkg_neighbors(namespace: str, node_id: str, limit: int = 200) -> Dict[str, Any]:
    """1-hop neighborhood of a node in the workspace rich graph (node-expand + queries)."""
    if not namespace.strip() or not node_id:
        raise HTTPException(status_code=422, detail="namespace and node_id required")
    return graph_store.rkg_neighbors(namespace, node_id, limit)


@app.get("/rkg/search", dependencies=[Depends(require_token)])
def rkg_search(namespace: str, q: str = "", limit: int = 20) -> Dict[str, Any]:
    """Find entities in the workspace rich graph by label (atlas #672) — cross-folder explorer entry."""
    if not namespace.strip():
        raise HTTPException(status_code=422, detail="namespace required")
    return {"results": graph_store.rkg_search(namespace, q, limit)}


@app.get("/rkg/dedup", dependencies=[Depends(require_token)])
async def rkg_dedup(namespace: str, limit: int = 50, confidence_floor: float = 0.8,
                    jaccard: float = 0.6, acronym: bool = True, containment: bool = True,
                    band_high: float = 0.85) -> Dict[str, Any]:
    """Duplicate-entity suggestions over the rich graph (atlas #674) — mirrors /dedup/suggest for the
    Semantica-extracted entities. Detection only; a human confirms via /rkg/merge."""
    if not namespace.strip():
        raise HTTPException(status_code=422, detail="namespace required")
    if not config.OPENAI_API_KEY:
        raise HTTPException(status_code=503, detail="LLM not configured (OPENAI_API_KEY unset)")
    sugg = await dedup.rkg_suggest(namespace, limit=limit, confidence_floor=confidence_floor,
                                   jaccard=jaccard, acronym=acronym, containment=containment, band_high=band_high)
    return {"namespace": namespace, "suggestions": sugg, "count": len(sugg)}


class RkgMergeBody(BaseModel):
    namespace: str
    from_id: str
    into_id: str
    canonical_label: str = ""


@app.post("/rkg/merge", dependencies=[Depends(require_token)])
def rkg_merge(body: RkgMergeBody) -> Dict[str, Any]:
    """Fold one rich-graph entity into another (atlas #674) — human-confirmed dedup merge."""
    if not body.namespace.strip() or not body.from_id or not body.into_id:
        raise HTTPException(status_code=422, detail="namespace, from_id, into_id required")
    if body.from_id == body.into_id:
        raise HTTPException(status_code=422, detail="from_id and into_id must differ")
    try:
        counts = graph_store.rkg_merge(body.namespace, body.from_id, body.into_id, body.canonical_label)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"graph store error: {exc}")
    return {"namespace": body.namespace, **counts}


@app.get("/impact", dependencies=[Depends(require_token)])
def impact(namespace: str, node_id: str, max_depth: int = 6) -> Dict[str, Any]:
    return graph_store.impact(namespace, node_id, max_depth)


@app.get("/provenance", dependencies=[Depends(require_token)])
def provenance(namespace: str, node_id: str, max_depth: int = 5) -> Dict[str, Any]:
    """Upstream ancestry of a node ("why does this exist?") — labeled ancestors, nearest first."""
    return graph_store.provenance(namespace, node_id, max_depth)


@app.get("/coverage", dependencies=[Depends(require_token)])
def coverage(namespace: str) -> Dict[str, Any]:
    return {"namespace": namespace, "coverage_gaps": graph_store.coverage_gaps(namespace)}


@app.get("/hotspots", dependencies=[Depends(require_token)])
def hotspots(namespace: str, top_n: int = 10) -> Dict[str, Any]:
    return {"namespace": namespace, "hotspots": graph_store.hotspots(namespace, top_n)}


@app.get("/stats", dependencies=[Depends(require_token)])
def stats(namespace: str) -> Dict[str, Any]:
    return graph_store.stats(namespace)


@app.get("/dedup/suggest", dependencies=[Depends(require_token)])
async def dedup_suggest(namespace: str, min_docs: int = 2, limit: int = 50,
                        confidence_floor: float = 0.6, jaccard: float = 0.5,
                        acronym: bool = True, containment: bool = True,
                        band_high: float = 0.85) -> Dict[str, Any]:
    """Suggested near-duplicate glossary merges (atlas #636) — detection only, human-confirmed later.
    Each suggestion carries a confidence + band (atlas #639). The `confidence_floor`/`jaccard`/`acronym`/
    `containment`/`band_high` knobs are the caller's resolved workspace/repo policy (atlas #638) — Atlas
    passes them; they default to the original constants for any other caller."""
    if not config.OPENAI_API_KEY:
        raise HTTPException(status_code=503, detail="LLM not configured (OPENAI_API_KEY unset)")
    suggestions = await dedup.suggest(namespace, min_docs=min_docs, limit=limit,
                                      confidence_floor=confidence_floor, jaccard=jaccard,
                                      acronym=acronym, containment=containment, band_high=band_high)
    return {"namespace": namespace, "suggestions": suggestions, "count": len(suggestions)}


@app.get("/dedup/shared-docs", dependencies=[Depends(require_token)])
async def dedup_shared_docs(namespace: str, a: str, b: str, limit: int = 50) -> Dict[str, Any]:
    """The docs that mention BOTH terms of a dedup pair — the evidence behind the merge, so a reviewer
    can open them (atlas #684). Returns [{id, label}] doc nodes; Atlas resolves ids → real docs."""
    docs = graph_store.shared_mention_doc_ids(namespace, a, b, limit=limit)
    return {"docs": [{"id": did, "label": lbl} for did, lbl in docs]}


@app.get("/term-docs", dependencies=[Depends(require_token)])
async def term_docs(namespace: str, term_id: str, limit: int = 200) -> Dict[str, Any]:
    """The docs that mention a single Term — so the glossary shows WHICH documents a term appears in
    (atlas #693). Returns [{id, label}] doc nodes; Atlas resolves ids → real docs."""
    docs = graph_store.term_mention_docs(namespace, term_id, limit=limit)
    return {"docs": [{"id": did, "label": lbl} for did, lbl in docs]}


class ConflictBody(BaseModel):
    namespace: str
    documents: List[dict] = []   # [{id, text}] — graph-svc doesn't persist doc text, so Atlas supplies it
    min_docs: int = 2
    limit: int = 50
    resolved: List[str] = []     # term ids a human has already resolved — skip them (atlas #641)
    confidence_floor: float = 0.6  # conflict sensitivity — resolved workspace/repo policy (atlas #638)
    band_high: float = 0.85        # confidence band cut-off — resolved workspace/repo policy (atlas #638)


@app.post("/conflict/suggest", dependencies=[Depends(require_token)])
async def conflict_suggest(body: ConflictBody) -> Dict[str, Any]:
    """Glossary terms DEFINED DIVERGENTLY across documents (atlas #639) — one term, contradictory meanings
    a human must reconcile. Detection only, confidence-scored + banded. Sibling of /dedup/suggest. Terms in
    `resolved` (a human declared the canonical definition, #641) are skipped. `confidence_floor`/`band_high`
    are the caller's resolved workspace/repo policy (atlas #638)."""
    if not body.namespace.strip():
        raise HTTPException(status_code=422, detail="namespace required")
    if not config.OPENAI_API_KEY:
        raise HTTPException(status_code=503, detail="LLM not configured (OPENAI_API_KEY unset)")
    findings = await conflict.suggest(body.namespace, body.documents, body.min_docs, body.limit,
                                      resolved=body.resolved, confidence_floor=body.confidence_floor,
                                      band_high=body.band_high)
    return {"namespace": body.namespace, "conflicts": findings, "count": len(findings)}
