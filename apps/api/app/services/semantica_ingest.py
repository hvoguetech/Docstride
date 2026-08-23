"""Atlas-mediated ingest → Semantica graph substrate (atlas #620, epic #607 / spike #618).

Atlas extracts each workspace's artifact spine (specs · sections · ACs · issues · runs · PRs · tests ·
decisions) from its OWN Postgres and PUSHES the node/edge lists to the standalone Semantica service —
so Atlas's database never leaves its boundary (no cross-service DB credentials). Multi-tenant: one
namespace / named graph per ``workspace_id`` (``ns = ws_<workspace_id>``); node ids are workspace-
prefixed so tenants can never share a node.

Gated: a no-op dry-run (returns counts) unless ``SEMANTICA_INGEST_ENABLED`` and ``SEMANTICA_URL`` are
set. Seeds from explicit FKs (trustworthy skeleton); NLP-extracted edges layer on later, confidence-
scored. Assumptions / change-events (``Assumption(status)``+``RESTS_ON``, ``ChangeEvent``+``AFFECTS``)
join once those tables land (#611/#610).
"""
from __future__ import annotations

import logging
import re
from typing import List, Tuple

from sqlalchemy import text
from sqlalchemy.orm import Session

from ..core.config import settings

logger = logging.getLogger(__name__)

_TERM_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _namespace(workspace_id: str) -> str:
    return f"ws_{workspace_id}"


def term_slug(label: str) -> str:
    """Mirror graph-svc extract._slug so a label deterministically maps to its Term node id (atlas #642)."""
    return _TERM_SLUG_RE.sub("-", (label or "").lower().strip()).strip("-")[:60]


def term_id_for(workspace_id: str, label: str) -> str:
    """The graph Term node id for a label — ``ws_<id>:term:<slug>`` (deterministic, no lookup)."""
    return f"{_namespace(workspace_id)}:term:{term_slug(label)}"


def term_backlinks(db: Session, workspace_id: str, label: str) -> List[dict]:
    """Docs in a workspace whose current markdown references ``[[label]]`` (atlas #642 backlinks). Case-
    insensitive + whitespace-tolerant inside the brackets. Returns [{id, title}]. Read-only text scan."""
    lbl = (label or "").strip()
    if not lbl:
        return []
    esc = re.sub(r"([.^$*+?()\[\]{}|\\])", r"\\\1", lbl)          # escape regex metachars in the label
    pattern = r"\[\[[[:space:]]*" + esc + r"[[:space:]]*\]\]"      # POSIX class — Postgres regex
    rows = db.execute(text(
        "select d.id, d.title from documents d "
        "join document_revisions dr on dr.id = d.current_revision_id "
        "where d.workspace_id = :ws and dr.content_text ~* :pat"),
        {"ws": str(workspace_id), "pat": pattern}).fetchall()
    return [{"id": str(r[0]), "title": r[1]} for r in rows]


def extract_workspace_spine(db: Session, workspace_id: str) -> Tuple[List[dict], List[dict]]:
    """Read-only, workspace-scoped extraction → (nodes, edges). Node ids are namespaced for isolation."""
    ns = _namespace(workspace_id)
    nodes: List[dict] = []
    edges: List[dict] = []
    seen: set = set()

    def N(raw, ntype, label, status=None):
        if raw is None:
            return
        nid = f"{ns}:{raw}"
        if nid not in seen:
            seen.add(nid)
            props = {"type": ntype, "workspace_id": str(workspace_id)}
            if status:
                props["status"] = status
            nodes.append({"id": nid, "type": ntype, "label": (label or "")[:120], "properties": props})

    def E(s, d, t):
        if s is not None and d is not None:
            edges.append({"source": f"{ns}:{s}", "target": f"{ns}:{d}", "type": t})

    p = {"ws": str(workspace_id)}
    repo_ids = [str(r[0]) for r in db.execute(
        text("select id from repositories where workspace_id = :ws"), p).fetchall()]
    rp = {"ids": repo_ids}

    for did, title in db.execute(text(
            "select id, title from documents where workspace_id = :ws"), p):
        N(did, "Doc", title)
    for sid, did, title, li in db.execute(text(
            "select s.id, s.document_id, s.title, s.linked_issue_id from spec_sections s "
            "join documents d on d.id=s.document_id where d.workspace_id = :ws"), p):
        N(sid, "Section", title); E(did, sid, "HAS_SECTION")
        if li:
            E(sid, li, "LINKED_TO")
    for aid, sid, desc, li in db.execute(text(
            "select a.id, a.section_id, a.description, a.linked_issue_id from acceptance_criteria a "
            "join spec_sections s on s.id=a.section_id join documents d on d.id=s.document_id "
            "where d.workspace_id = :ws"), p):
        N(aid, "AC", desc); E(sid, aid, "HAS_AC")
        if li:
            E(aid, li, "LINKED_TO")

    if repo_ids:
        for tid, aid in db.execute(text(
                "select id, acceptance_criterion_id from test_case_specs "
                "where repository_id::text = any(:ids) and acceptance_criterion_id is not null"), rp):
            N(tid, "TestSpec", "test"); E(aid, tid, "VERIFIED_BY")
        for iid, num, title in db.execute(text(
                "select id, number, title from issues where repository_id::text = any(:ids)"), rp):
            N(iid, "Issue", f"#{num} {title}")
        for iid, did in db.execute(text(
                "select i.issue_id, i.document_id from issue_documents i "
                "join issues s on s.id=i.issue_id where s.repository_id::text = any(:ids)"), rp):
            E(iid, did, "SPECIFIED_BY")
        for rid, iid in db.execute(text(
                "select id, issue_id from agent_runs where repository_id::text = any(:ids) and issue_id is not null"), rp):
            N(rid, "Run", "run"); E(rid, iid, "WORKS_ON")
        for pid, iid in db.execute(text(
                "select id, issue_id from linked_pull_requests where repository_id::text = any(:ids) and issue_id is not null"), rp):
            N(pid, "PR", "pr"); E(pid, iid, "LINKED_TO")

    for did2, hdr, rid in db.execute(text(
            "select id, header, run_id from decisions where workspace_id = :ws"), p):
        N(did2, "Decision", hdr)
        if rid:
            E(did2, rid, "FROM_RUN")

    return nodes, edges


def _target():
    """(base_url, headers, ingest_path, terms_path). Prefer the Atlas-owned graph-svc (#626, X-Internal-
    Token); fall back to the legacy Semantica service (X-API-Key) when GRAPH_SVC_URL is unset."""
    if settings.GRAPH_SVC_URL:
        h = {"Content-Type": "application/json"}
        if settings.GRAPH_SVC_TOKEN:
            h["X-Internal-Token"] = settings.GRAPH_SVC_TOKEN
        return settings.GRAPH_SVC_URL.rstrip("/"), h, "/ingest", "/extract-terms"
    h = {"Content-Type": "application/json"}
    if settings.SEMANTICA_API_KEY:
        h["X-API-Key"] = settings.SEMANTICA_API_KEY
    return (settings.SEMANTICA_URL or "").rstrip("/"), h, "/api/graph/ingest", "/api/graph/extract-terms"


def push_graph(namespace: str, nodes: List[dict], edges: List[dict]) -> dict:
    """Push a workspace graph to the graph service — one persistent FalkorDB graph per tenant."""
    import httpx

    base, headers, ingest_path, _ = _target()
    with httpx.Client(timeout=60.0) as client:
        r = client.post(base + ingest_path, headers=headers,
                        json={"namespace": namespace, "nodes": nodes, "edges": edges})
        r.raise_for_status()
        return r.json()


def graph_merge(namespace: str, from_id: str, into_id: str, canonical_label: str) -> dict:
    """Immediately fold one Term node into another in the LIVE tenant graph (atlas #637) — repoint its
    MENTIONS onto the canonical node, set the canonical label, delete the absorbed node. graph-svc only
    (POST /merge); returns a skipped status when GRAPH_SVC_URL is unset. The DURABLE record is the
    persisted term alias (re-applied on every reindex); this is just the instant path at confirm time."""
    import httpx

    if not settings.GRAPH_SVC_URL:
        return {"status": "skipped", "reason": "GRAPH_SVC_URL unset"}
    base, headers, _, _ = _target()
    with httpx.Client(timeout=60.0) as client:
        r = client.post(base + "/merge", headers=headers,
                        json={"namespace": namespace, "from_id": from_id, "into_id": into_id,
                              "canonical_label": canonical_label})
        r.raise_for_status()
        return r.json()


def workspace_aliases(db: Session, workspace_id: str) -> List[dict]:
    """Confirmed glossary merges for a workspace → [{from, to, label}], sent with every term ingest so a
    human-approved merge (atlas #637) is re-folded on each reindex and survives the 6h reconcile. Returns
    [] on any read error (e.g. a fresh dev DB before the 0124 migration) so ingest degrades gracefully."""
    try:
        rows = db.execute(text(
            "select alias_term_id, canonical_term_id, canonical_label from term_aliases "
            "where workspace_id = :ws"), {"ws": str(workspace_id)}).fetchall()
    except Exception as exc:  # never let alias lookup break ingest
        logger.warning("term_aliases lookup failed for ws=%s: %s", workspace_id, exc)
        return []
    return [{"from": r[0], "to": r[1], "label": r[2]} for r in rows]


def workspace_blocklist(db: Session, workspace_id: str) -> List[str]:
    """Term ids a human REMOVED for a workspace (atlas #664) → sent with every term ingest so a removed
    term is dropped BEFORE the graph MERGE and never reappears when its source docs are re-extracted.
    [] on any read error (e.g. a fresh dev DB before the 0138 migration) so ingest degrades gracefully."""
    try:
        rows = db.execute(text(
            "select term_id from term_blocklist where workspace_id = :ws"),
            {"ws": str(workspace_id)}).fetchall()
    except Exception as exc:  # never let blocklist lookup break ingest
        logger.warning("term_blocklist lookup failed for ws=%s: %s", workspace_id, exc)
        return []
    return [r[0] for r in rows]


def graph_delete_term(namespace: str, term_id: str) -> dict:
    """Delete one glossary Term node from the LIVE tenant graph (atlas #664) — the instant purge at removal
    time. graph-svc only (POST /term/remove); returns skipped when GRAPH_SVC_URL is unset. The DURABLE
    record is the persisted workspace blocklist (re-applied on every reindex)."""
    import httpx

    if not settings.GRAPH_SVC_URL:
        return {"status": "skipped", "reason": "GRAPH_SVC_URL unset"}
    base, headers, _, _ = _target()
    with httpx.Client(timeout=30.0) as client:
        r = client.post(base + "/term/remove", headers=headers,
                        json={"namespace": namespace, "term_id": term_id})
        r.raise_for_status()
        return r.json()


def workspace_resolution_ids(db: Session, workspace_id: str) -> List[str]:
    """Term ids a human has RESOLVED for a workspace (atlas #641) — conflict detection skips these so a
    resolved conflict stops re-surfacing (and it holds across the 6h reconcile). [] on any read error
    (e.g. a fresh dev DB before the 0125 migration)."""
    try:
        rows = db.execute(text(
            "select term_id from term_resolutions where workspace_id = :ws"),
            {"ws": str(workspace_id)}).fetchall()
    except Exception as exc:
        logger.warning("term_resolutions lookup failed for ws=%s: %s", workspace_id, exc)
        return []
    return [r[0] for r in rows]


def graph_get(path: str, params: dict) -> dict:
    """GET a graph-svc read endpoint (impact / coverage / hotspots / stats) — the query surface for the
    #613/MCP read tools. graph-svc only (legacy Semantica has no such routes); callers gate on
    GRAPH_SVC_URL. Read-only, per-tenant (namespace scopes the tenant graph)."""
    import httpx

    base, headers, _, _ = _target()
    with httpx.Client(timeout=30.0) as client:
        r = client.get(base + path, headers=headers, params=params)
        r.raise_for_status()
        return r.json()


def graph_post(path: str, payload: dict) -> dict:
    """POST to a graph-svc analysis endpoint that needs a request body (e.g. /conflict/suggest, which is
    fed the tenant's doc texts because graph-svc doesn't persist them). graph-svc only; callers gate on
    GRAPH_SVC_URL. Generous timeout — these run per-term LLM adjudication server-side (atlas #639)."""
    import httpx

    base, headers, _, _ = _target()
    with httpx.Client(timeout=150.0) as client:
        r = client.post(base + path, headers=headers, json=payload)
        r.raise_for_status()
        return r.json()


def semantica_svc_extract(text_in: str, *, method: str = "llm",
                          entity_types: "List[str] | None" = None,
                          relation_types: "List[str] | None" = None,
                          timeout: float = 120.0) -> dict:
    """Call the Semantica KG service (slim cloud build) to extract TYPED entities + relations from text
    (atlas rich-KG, additive alongside graph-svc). POST /api/enrich/extract, X-API-Key auth. Passing
    ``entity_types``/``relation_types`` (a schema) makes the LLM enumerate those categories exhaustively —
    a big recall win. Returns {entities, relations}; raises if SEMANTICA_SVC_URL is unset (caller gates)."""
    import httpx

    if not settings.SEMANTICA_SVC_URL:
        raise RuntimeError("SEMANTICA_SVC_URL unset")
    base = settings.SEMANTICA_SVC_URL.rstrip("/")
    headers = {"X-API-Key": settings.SEMANTICA_SVC_TOKEN or ""}
    payload = {"text": text_in, "method": method}
    if entity_types:
        payload["entity_types"] = entity_types
    if relation_types:
        payload["relation_types"] = relation_types
    with httpx.Client(timeout=timeout) as client:
        r = client.post(base + "/api/enrich/extract", headers=headers, json=payload)
        r.raise_for_status()
        return r.json()


def rkg_replace(namespace: str, folder: str, nodes: List[dict], edges: List[dict]) -> dict:
    """Persist a folder's rich KG into the per-workspace rich graph in graph-svc (atlas #671). Best-effort;
    skipped when GRAPH_SVC_URL is unset. Shared nodes + folder-tagged edges (re-scan replaces the folder)."""
    import httpx

    if not settings.GRAPH_SVC_URL:
        return {"status": "skipped", "reason": "GRAPH_SVC_URL unset"}
    base, headers, _, _ = _target()
    with httpx.Client(timeout=60.0) as client:
        r = client.post(base + "/rkg/replace", headers=headers,
                        json={"namespace": namespace, "folder": folder, "nodes": nodes, "edges": edges})
        r.raise_for_status()
        return r.json()


def rkg_neighbors(namespace: str, node_id: str, limit: int = 200) -> dict:
    """1-hop neighborhood of a node in the workspace rich graph (graph-svc /rkg/neighbors, atlas #671)."""
    return graph_get("/rkg/neighbors", {"namespace": namespace, "node_id": node_id, "limit": limit})


def rkg_search(namespace: str, q: str, limit: int = 20) -> dict:
    """Search entities in the workspace rich graph by label (graph-svc /rkg/search, atlas #672)."""
    return graph_get("/rkg/search", {"namespace": namespace, "q": q, "limit": limit})


def rkg_dedup(namespace: str, params: dict) -> dict:
    """Duplicate-entity suggestions over the rich graph (graph-svc /rkg/dedup, atlas #674)."""
    return graph_get("/rkg/dedup", {"namespace": namespace, **params})


def rkg_merge(namespace: str, from_id: str, into_id: str, canonical_label: str = "") -> dict:
    """Fold one rich-graph entity into another (graph-svc /rkg/merge, atlas #674)."""
    return graph_post("/rkg/merge", {"namespace": namespace, "from_id": from_id,
                                     "into_id": into_id, "canonical_label": canonical_label})


def extract_doc_texts(db: Session, workspace_id: str) -> List[dict]:
    """Each workspace doc's current-revision markdown → [{id: <namespaced doc id>, text}] for content
    extraction (#621). Node id matches the structural graph so terms link to the right doc node."""
    ns = _namespace(workspace_id)
    out: List[dict] = []
    for did, txt in db.execute(text(
            "select d.id, dr.content_text from documents d "
            "join document_revisions dr on dr.id = d.current_revision_id "
            "where d.workspace_id = :ws and dr.content_text is not null and length(dr.content_text) > 0"),
            {"ws": str(workspace_id)}):
        out.append({"id": f"{ns}:{did}", "text": txt})
    return out


def push_terms(namespace: str, documents: List[dict], batch_size: int = 12,
               aliases: "List[dict] | None" = None, blocklist: "List[str] | None" = None) -> dict:
    """Send doc texts to Semantica's term-extraction endpoint (LLM/NER → Term nodes + MENTIONS edges).
    Batched: LLM extraction is one call per doc server-side, so we chunk to keep each HTTP request well
    under timeout. The endpoint MERGEs into the tenant FalkorDB graph, so batches accumulate. ``aliases``
    ([{from, to, label}], atlas #637) are re-applied server-side so human-confirmed merges survive."""
    import httpx

    base, headers, _, terms_path = _target()
    url = base + terms_path
    agg = {"documents": 0, "terms": 0, "mentions": 0, "method": None, "batches": 0}
    with httpx.Client(timeout=150.0) as client:
        for i in range(0, len(documents), batch_size):
            batch = documents[i:i + batch_size]
            body = {"namespace": namespace, "documents": batch}
            if aliases:
                body["aliases"] = aliases
            if blocklist:
                body["blocklist"] = blocklist
            r = client.post(url, headers=headers, json=body)
            r.raise_for_status()
            j = r.json()
            agg["documents"] += j.get("documents", 0)
            agg["terms"] += j.get("terms", 0)
            agg["mentions"] += j.get("mentions", 0)
            agg["method"] = j.get("method")
            agg["batches"] += 1
    return agg


# ── Entity-grain incremental (atlas #631) ──────────────────────────────────────────────────────────
def extract_entity_delta(db: Session, workspace_id: str, kind: str, entity_id: str) -> dict:
    """Extract just ONE changed entity's subtree/neighborhood → a partial-upsert payload for graph-svc
    /upsert (not the whole workspace). Returns {status, namespace, nodes, stub_nodes, edges, prune,
    resets, delete_node_ids, doc_texts}. ``status='gone'`` (with delete_node_ids) when the entity no
    longer exists → its node is removed. Ownership is respected: a doc delta re-extracts its Section/AC
    subtree (+VERIFIED_BY, +LINKED_TO, +terms) but KEEPS the Doc node so issue→doc SPECIFIED_BY survives;
    an issue delta resets only edges the issue owns, scoped by peer type so it can't drop doc-owned edges."""
    ns = _namespace(workspace_id)
    def nid(raw):
        return f"{ns}:{raw}"

    nodes: List[dict] = []
    stub_nodes: List[dict] = []
    edges: List[dict] = []
    prune: List[dict] = []
    resets: List[dict] = []
    doc_texts: List[dict] = []
    seen: set = set()

    def N(raw, ntype, label, stub=False):
        if raw is None:
            return
        i = nid(raw)
        if i in seen:
            return
        seen.add(i)
        (stub_nodes if stub else nodes).append(
            {"id": i, "type": ntype, "label": (label or "")[:120],
             "properties": {"type": ntype, "workspace_id": str(workspace_id)}})

    def E(s, d, t):
        if s is not None and d is not None:
            edges.append({"source": nid(s), "target": nid(d), "type": t})

    base = {"namespace": ns, "nodes": nodes, "stub_nodes": stub_nodes, "edges": edges,
            "prune": prune, "resets": resets, "delete_node_ids": [], "doc_texts": doc_texts}
    ws = {"ws": str(workspace_id)}

    if kind == "doc":
        row = db.execute(text(
            "select d.id, d.title, dr.content_text from documents d "
            "left join document_revisions dr on dr.id = d.current_revision_id "
            "where d.id = :id and d.workspace_id = :ws"), {"id": entity_id, **ws}).fetchone()
        if not row:
            return {**base, "status": "gone", "delete_node_ids": [nid(entity_id)]}
        did, title, content = row
        N(did, "Doc", title)                                 # authoritative — keep the node (SPECIFIED_BY safe)
        # Replace the whole section/AC subtree so removed sections/ACs are dropped, not just added.
        prune.append({"root_id": nid(did), "via_rtypes": ["HAS_SECTION", "HAS_AC"], "max_depth": 2})
        resets.append({"id": nid(did), "dir": "out", "rtype": "MENTIONS"})   # cleared; re-added by push_terms
        for sid, stitle, sli in db.execute(text(
                "select id, title, linked_issue_id from spec_sections where document_id = :id"),
                {"id": did}):
            N(sid, "Section", stitle); E(did, sid, "HAS_SECTION")
            if sli:
                N(sli, "Issue", "issue", stub=True); E(sid, sli, "LINKED_TO")
            for aid, adesc, ali in db.execute(text(
                    "select id, description, linked_issue_id from acceptance_criteria where section_id = :sid"),
                    {"sid": sid}):
                N(aid, "AC", adesc); E(sid, aid, "HAS_AC")
                if ali:
                    N(ali, "Issue", "issue", stub=True); E(aid, ali, "LINKED_TO")
                for (tid,) in db.execute(text(
                        "select id from test_case_specs where acceptance_criterion_id = :aid"), {"aid": aid}):
                    N(tid, "TestSpec", "test", stub=True); E(aid, tid, "VERIFIED_BY")
        if content and content.strip():
            doc_texts.append({"id": nid(did), "text": content})
        return {**base, "status": "ok"}

    if kind == "issue":
        row = db.execute(text(
            "select i.id, i.number, i.title from issues i join repositories r on r.id = i.repository_id "
            "where i.id = :id and r.workspace_id = :ws"), {"id": entity_id, **ws}).fetchone()
        if not row:
            return {**base, "status": "gone", "delete_node_ids": [nid(entity_id)]}
        iid, num, title = row
        N(iid, "Issue", f"#{num} {title}")
        # Reset only the edges the ISSUE owns (scoped by peer type so doc-owned Section/AC→Issue survive).
        resets.append({"id": nid(iid), "dir": "out", "rtype": "SPECIFIED_BY"})
        resets.append({"id": nid(iid), "dir": "in", "rtype": "WORKS_ON"})
        resets.append({"id": nid(iid), "dir": "in", "rtype": "LINKED_TO", "peer_ntype": "PR"})
        for (docid,) in db.execute(text(
                "select document_id from issue_documents where issue_id = :id"), {"id": iid}):
            N(docid, "Doc", "doc", stub=True); E(iid, docid, "SPECIFIED_BY")
        for (rid,) in db.execute(text(
                "select id from agent_runs where issue_id = :id"), {"id": iid}):
            N(rid, "Run", "run", stub=True); E(rid, iid, "WORKS_ON")
        for (pid,) in db.execute(text(
                "select id from linked_pull_requests where issue_id = :id"), {"id": iid}):
            N(pid, "PR", "pr", stub=True); E(pid, iid, "LINKED_TO")
        return {**base, "status": "ok"}

    if kind == "decision":
        row = db.execute(text(
            "select id, header, run_id from decisions where id = :id and workspace_id = :ws"),
            {"id": entity_id, **ws}).fetchone()
        if not row:
            return {**base, "status": "gone", "delete_node_ids": [nid(entity_id)]}
        deid, hdr, rid = row
        N(deid, "Decision", hdr)
        resets.append({"id": nid(deid), "dir": "out", "rtype": "FROM_RUN"})
        if rid:
            N(rid, "Run", "run", stub=True); E(deid, rid, "FROM_RUN")
        return {**base, "status": "ok"}

    return {**base, "status": "unknown_kind"}


def push_upsert(namespace: str, payload: dict) -> dict:
    """POST a partial-upsert payload to graph-svc /upsert (graph-svc only; the legacy Semantica target
    has no partial path — callers fall back to a full reindex when GRAPH_SVC_URL is unset)."""
    import httpx

    base, headers, _, _ = _target()
    with httpx.Client(timeout=120.0) as client:
        r = client.post(base + "/upsert", headers=headers, json={"namespace": namespace, **payload})
        r.raise_for_status()
        return r.json()


def reindex_entity(db: Session, workspace_id: str, kind: str, entity_id: str, with_terms: bool = True) -> dict:
    """Incremental refresh of one changed entity (atlas #631). Falls back to a full-workspace reindex
    when incremental is disabled or the target has no /upsert (legacy Semantica)."""
    ns = _namespace(workspace_id)
    meta = {"workspace_id": str(workspace_id), "namespace": ns, "kind": kind, "entity_id": str(entity_id)}
    if not settings.SEMANTICA_INGEST_ENABLED or not (settings.GRAPH_SVC_URL or settings.SEMANTICA_URL):
        return {**meta, "status": "dry_run", "reason": "SEMANTICA_INGEST_ENABLED/target URL not set"}
    if not settings.SEMANTICA_INCREMENTAL_ENABLED or not settings.GRAPH_SVC_URL:
        # No partial-upsert path (or incremental off) → keep it correct with a full structural refresh.
        res = reindex_workspace(db, workspace_id, with_terms=False)
        return {**meta, "status": res.get("status"), "fallback": "workspace", "workspace": res}

    delta = extract_entity_delta(db, workspace_id, kind, str(entity_id))
    if delta.get("status") == "unknown_kind":
        return {**meta, "status": "unknown_kind"}
    payload = {k: delta[k] for k in
               ("nodes", "stub_nodes", "edges", "prune", "resets", "delete_node_ids")}
    try:
        resp = push_upsert(ns, payload)
        out = {**meta, "status": "pushed", "removed": delta.get("status") == "gone", "graph_svc": resp}
    except Exception as exc:
        logger.warning("semantica entity upsert failed for ws=%s %s=%s: %s",
                       workspace_id, kind, entity_id, exc)
        return {**meta, "status": "error", "error": str(exc)}
    if with_terms and kind == "doc" and delta.get("doc_texts"):
        try:
            out["terms"] = push_terms(ns, delta["doc_texts"], aliases=workspace_aliases(db, workspace_id),
                                      blocklist=workspace_blocklist(db, workspace_id))
        except Exception as exc:
            logger.warning("semantica entity term extraction failed for ws=%s doc=%s: %s",
                           workspace_id, entity_id, exc)
            out["terms_error"] = str(exc)
    return out


def reindex_workspace(db: Session, workspace_id: str, with_terms: bool = True) -> dict:
    """Extract + push one workspace's graph (structural spine + optional content terms). No-op dry-run
    (returns counts) when disabled/unconfigured."""
    ns = _namespace(workspace_id)
    nodes, edges = extract_workspace_spine(db, workspace_id)
    base = {"workspace_id": str(workspace_id), "namespace": ns, "nodes": len(nodes), "edges": len(edges)}
    if not settings.SEMANTICA_INGEST_ENABLED or not (settings.GRAPH_SVC_URL or settings.SEMANTICA_URL):
        return {**base, "status": "dry_run", "reason": "SEMANTICA_INGEST_ENABLED/target URL not set"}
    try:
        resp = push_graph(ns, nodes, edges)
        out = {**base, "status": "pushed", "graph_svc": resp}
    except Exception as exc:  # never let ingest break a request; surface the error
        logger.warning("semantica ingest failed for ws=%s: %s", workspace_id, exc)
        return {**base, "status": "error", "error": str(exc)}
    if with_terms:                              # content extraction (#621) — best-effort on top of spine
        try:
            docs = extract_doc_texts(db, workspace_id)
            aliases = workspace_aliases(db, workspace_id)
            blocklist = workspace_blocklist(db, workspace_id)
            out["terms"] = (push_terms(ns, docs, aliases=aliases, blocklist=blocklist)
                            if docs else {"documents": 0, "terms": 0})
        except Exception as exc:
            logger.warning("semantica term extraction failed for ws=%s: %s", workspace_id, exc)
            out["terms_error"] = str(exc)
    return out
