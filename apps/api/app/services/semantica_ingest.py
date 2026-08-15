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
from typing import List, Tuple

from sqlalchemy import text
from sqlalchemy.orm import Session

from ..core.config import settings

logger = logging.getLogger(__name__)


def _namespace(workspace_id: str) -> str:
    return f"ws_{workspace_id}"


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


def push_terms(namespace: str, documents: List[dict], batch_size: int = 12) -> dict:
    """Send doc texts to Semantica's term-extraction endpoint (LLM/NER → Term nodes + MENTIONS edges).
    Batched: LLM extraction is one call per doc server-side, so we chunk to keep each HTTP request well
    under timeout. The endpoint MERGEs into the tenant FalkorDB graph, so batches accumulate."""
    import httpx

    base, headers, _, terms_path = _target()
    url = base + terms_path
    agg = {"documents": 0, "terms": 0, "mentions": 0, "method": None, "batches": 0}
    with httpx.Client(timeout=150.0) as client:
        for i in range(0, len(documents), batch_size):
            batch = documents[i:i + batch_size]
            r = client.post(url, headers=headers, json={"namespace": namespace, "documents": batch})
            r.raise_for_status()
            j = r.json()
            agg["documents"] += j.get("documents", 0)
            agg["terms"] += j.get("terms", 0)
            agg["mentions"] += j.get("mentions", 0)
            agg["method"] = j.get("method")
            agg["batches"] += 1
    return agg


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
            out["terms"] = push_terms(ns, docs) if docs else {"documents": 0, "terms": 0}
        except Exception as exc:
            logger.warning("semantica term extraction failed for ws=%s: %s", workspace_id, exc)
            out["terms_error"] = str(exc)
    return out
