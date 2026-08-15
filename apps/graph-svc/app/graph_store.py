"""FalkorDB-backed per-tenant graph store + query traversals (atlas #626).

One named graph per tenant (graph key = namespace = ws_<workspace_id>) → hard store-level isolation.
Nodes are `(:Entity {id, label, ntype})`, edges `[:REL {rtype}]`. All writes are idempotent; queries
are plain Cypher (impact/coverage) with betweenness via networkx (loaded from the tenant graph).
"""
from __future__ import annotations

from typing import Any, Dict, List

from .config import config

# edge rtypes a change propagates DOWN along (parent → child / thing → its dependents)
_DOWNSTREAM = ("HAS_SECTION", "HAS_AC", "VERIFIED_BY", "LINKED_TO", "RESTS_ON", "MENTIONS")


def _graph(namespace: str):
    from falkordb import FalkorDB
    db = FalkorDB(host=config.FALKORDB_HOST, port=config.FALKORDB_PORT)
    return db.select_graph(namespace)


def _ensure_index(g) -> None:
    try:
        g.query("CREATE INDEX FOR (n:Entity) ON (n.id)")
    except Exception:
        pass  # already exists


# ── writes ────────────────────────────────────────────────────────────────────────────────────────
def replace_structural(namespace: str, nodes: List[dict], edges: List[dict]) -> int:
    """Clear + rewrite the tenant graph's structural spine. Returns persisted node count."""
    g = _graph(namespace)
    _ensure_index(g)
    g.query("MATCH (n) DETACH DELETE n")
    n_rows = [{"id": str(n["id"]), "label": str(n.get("label", ""))[:200],
               "ntype": str(n.get("type") or (n.get("properties") or {}).get("type") or "Node")}
              for n in nodes if n.get("id")]
    e_rows = [{"s": str(e["source"]), "t": str(e["target"]), "r": str(e.get("type") or "REL")}
              for e in edges if e.get("source") and e.get("target")]
    if n_rows:
        g.query("UNWIND $rows AS r CREATE (:Entity {id:r.id, label:r.label, ntype:r.ntype})", {"rows": n_rows})
    if e_rows:
        g.query("UNWIND $rows AS r MATCH (a:Entity {id:r.s}), (b:Entity {id:r.t}) "
                "CREATE (a)-[:REL {rtype:r.r}]->(b)", {"rows": e_rows})
    res = g.query("MATCH (n) RETURN count(n)")
    return res.result_set[0][0] if res.result_set else len(n_rows)


def merge_terms(namespace: str, terms: List[dict], mentions: List[dict]) -> None:
    """Additively MERGE Term nodes + (doc)-[:MENTIONS]->(term) edges (does not clear the graph)."""
    g = _graph(namespace)
    _ensure_index(g)
    if terms:
        g.query("UNWIND $rows AS r MERGE (t:Entity {id:r.id}) "
                "ON CREATE SET t.ntype='Term', t.label=r.label", {"rows": terms})
    if mentions:
        g.query("UNWIND $rows AS r MATCH (d:Entity {id:r.doc}), (t:Entity {id:r.term_id}) "
                "MERGE (d)-[:REL {rtype:'MENTIONS'}]->(t)", {"rows": mentions})


# ── queries ───────────────────────────────────────────────────────────────────────────────────────
def impact(namespace: str, node_id: str, max_depth: int = 6) -> Dict[str, Any]:
    """Blast radius: downstream reachable set from node_id, grouped by type."""
    g = _graph(namespace)
    # Bind the path so we can constrain every hop to a downstream rtype.
    q = (f"MATCH path=(s:Entity {{id:$nid}})-[:REL*1..{int(max_depth)}]->(n:Entity) "
         "WHERE ALL(rel IN relationships(path) WHERE rel.rtype IN $rt) "
         "RETURN n.ntype AS type, count(DISTINCT n) AS cnt ORDER BY cnt DESC")
    res = g.query(q, {"nid": node_id, "rt": list(_DOWNSTREAM)})
    by_type = {row[0]: row[1] for row in (res.result_set or [])}
    total = sum(by_type.values())
    return {"node_id": node_id, "impacted_total": total, "by_type": by_type}


def coverage_gaps(namespace: str) -> Dict[str, int]:
    """Structural accountability gaps."""
    g = _graph(namespace)

    def _count(q: str) -> int:
        r = g.query(q)
        return r.result_set[0][0] if r.result_set else 0

    return {
        "acs_without_test": _count(
            "MATCH (a:Entity {ntype:'AC'}) WHERE NOT (a)-[:REL {rtype:'VERIFIED_BY'}]->() RETURN count(a)"),
        "sections_without_ac": _count(
            "MATCH (s:Entity {ntype:'Section'}) WHERE NOT (s)-[:REL {rtype:'HAS_AC'}]->() RETURN count(s)"),
        "issues_without_pr": _count(
            "MATCH (i:Entity {ntype:'Issue'}) WHERE NOT ()<-[:REL {rtype:'LINKED_TO'}]-(i) "
            "AND NOT (:Entity {ntype:'PR'})-[:REL {rtype:'LINKED_TO'}]->(i) RETURN count(i)"),
        "decisions_without_run": _count(
            "MATCH (d:Entity {ntype:'Decision'}) WHERE NOT (d)-[:REL {rtype:'FROM_RUN'}]->() RETURN count(d)"),
    }


def hotspots(namespace: str, top_n: int = 10) -> List[Dict[str, Any]]:
    """Most load-bearing nodes by betweenness centrality (networkx over the tenant graph)."""
    import networkx as nx
    g = _graph(namespace)
    edges = g.query("MATCH (a:Entity)-[:REL]->(b:Entity) RETURN a.id, b.id").result_set or []
    labels = {row[0]: (row[1], row[2]) for row in
              (g.query("MATCH (n:Entity) RETURN n.id, n.label, n.ntype").result_set or [])}
    G = nx.DiGraph()
    G.add_edges_from((e[0], e[1]) for e in edges)
    if G.number_of_nodes() == 0:
        return []
    bc = nx.betweenness_centrality(G)
    ranked = sorted(bc.items(), key=lambda kv: -kv[1])[:top_n]
    out = []
    for nid, score in ranked:
        label, ntype = labels.get(nid, (nid, "?"))
        out.append({"id": nid, "label": label, "type": ntype, "score": round(score, 4)})
    return out


def stats(namespace: str) -> Dict[str, Any]:
    g = _graph(namespace)
    n = g.query("MATCH (n) RETURN count(n)").result_set[0][0]
    e = g.query("MATCH ()-[r]->() RETURN count(r)").result_set[0][0]
    return {"namespace": namespace, "nodes": n, "edges": e}
