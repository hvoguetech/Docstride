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
# rtypes that explain why a node EXISTS — walked in reverse (nodes from which it's reachable): its
# containers/specifiers/precedents (spec→section→AC, issue↔doc, run→decision, assumption). Provenance.
_PROVENANCE = ("HAS_SECTION", "HAS_AC", "LINKED_TO", "SPECIFIED_BY", "WORKS_ON",
               "FROM_RUN", "VERIFIED_BY", "RESTS_ON", "MENTIONS")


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


def upsert(namespace: str, nodes: List[dict], stub_nodes: List[dict], edges: List[dict],
           prune: List[dict], resets: List[dict], delete_node_ids: List[str]) -> Dict[str, Any]:
    """Partial, entity-grain write (atlas #631) — mutate one entity's subtree/neighborhood WITHOUT
    clearing the tenant graph. Order matters (prune → delete → reset → merge → link) so we never delete
    an edge we just created:

      prune            [{root_id, via_rtypes}] — DETACH DELETE every node reachable from root along ONLY
                       those rtypes (root kept). Handles *removals* (e.g. a section/AC dropped in a new
                       doc revision) that an additive MERGE can't.
      delete_node_ids  hard-remove entities that no longer exist.
      resets           [{id, dir:'out'|'in', rtype, peer_ntype?}] — delete a specific edge CLASS on an
                       anchor. peer_ntype scopes it (so resetting an issue's inbound LINKED_TO from PRs
                       does NOT touch Section/AC→Issue LINKED_TO owned by the doc side).
      nodes            authoritative upsert (MERGE + SET label/ntype — always refresh).
      stub_nodes       edge endpoints we reference but don't own (MERGE + ON CREATE only — never clobber
                       a real node's label).
      edges            (re)create via MERGE (idempotent; no duplicate rels).
    """
    g = _graph(namespace)
    _ensure_index(g)
    counts = {"pruned": 0, "deleted": 0, "reset": 0, "nodes": 0, "edges": 0}

    for pr in prune or []:
        root = str(pr.get("root_id") or "")
        rts = [str(x) for x in (pr.get("via_rtypes") or [])]
        depth = int(pr.get("max_depth", 3))
        if not root or not rts:
            continue
        q = (f"MATCH path=(r:Entity {{id:$root}})-[:REL*1..{depth}]->(n:Entity) "
             "WHERE ALL(rel IN relationships(path) WHERE rel.rtype IN $rts) "
             "WITH DISTINCT n DETACH DELETE n RETURN count(n)")
        res = g.query(q, {"root": root, "rts": rts})
        counts["pruned"] += (res.result_set[0][0] if res.result_set else 0)

    dn = [str(i) for i in (delete_node_ids or []) if i]
    if dn:
        res = g.query("UNWIND $ids AS id MATCH (n:Entity {id:id}) "
                      "WITH n, count(n) AS c DETACH DELETE n RETURN sum(c)", {"ids": dn})
        counts["deleted"] += (res.result_set[0][0] if res.result_set and res.result_set[0][0] else 0)

    for rs in resets or []:
        anchor = str(rs.get("id") or "")
        rt = str(rs.get("rtype") or "")
        d = rs.get("dir", "out")
        peer = rs.get("peer_ntype")
        if not anchor or not rt:
            continue
        if d == "in":                                  # (peer)-[rt]->(anchor)
            q = "MATCH (p:Entity)-[r:REL {rtype:$rt}]->(a:Entity {id:$id}) "
            q += ("WHERE p.ntype=$peer " if peer else "")
        else:                                          # (anchor)-[rt]->(peer)
            q = "MATCH (a:Entity {id:$id})-[r:REL {rtype:$rt}]->(p:Entity) "
            q += ("WHERE p.ntype=$peer " if peer else "")
        q += "DELETE r RETURN count(r)"
        params = {"id": anchor, "rt": rt}
        if peer:
            params["peer"] = peer
        res = g.query(q, params)
        counts["reset"] += (res.result_set[0][0] if res.result_set else 0)

    n_rows = [{"id": str(n["id"]), "label": str(n.get("label", ""))[:200],
               "ntype": str(n.get("type") or (n.get("properties") or {}).get("type") or "Node")}
              for n in (nodes or []) if n.get("id")]
    if n_rows:
        g.query("UNWIND $rows AS r MERGE (n:Entity {id:r.id}) SET n.label=r.label, n.ntype=r.ntype",
                {"rows": n_rows})
    counts["nodes"] = len(n_rows)

    s_rows = [{"id": str(n["id"]), "label": str(n.get("label", ""))[:200],
               "ntype": str(n.get("type") or (n.get("properties") or {}).get("type") or "Node")}
              for n in (stub_nodes or []) if n.get("id")]
    if s_rows:
        g.query("UNWIND $rows AS r MERGE (n:Entity {id:r.id}) "
                "ON CREATE SET n.label=r.label, n.ntype=r.ntype", {"rows": s_rows})

    e_rows = [{"s": str(e["source"]), "t": str(e["target"]), "r": str(e.get("type") or "REL")}
              for e in (edges or []) if e.get("source") and e.get("target")]
    if e_rows:
        g.query("UNWIND $rows AS r MATCH (a:Entity {id:r.s}), (b:Entity {id:r.t}) "
                "MERGE (a)-[:REL {rtype:r.r}]->(b)", {"rows": e_rows})
    counts["edges"] = len(e_rows)

    total = g.query("MATCH (n) RETURN count(n)")
    counts["graph_nodes"] = total.result_set[0][0] if total.result_set else None
    return counts


def _apply_aliases(terms: List[dict], mentions: List[dict], aliases: List[dict]):
    """Rewrite absorbed term ids → their canonical (id + confirmed label) BEFORE the MERGE, so a human-
    confirmed merge (atlas #637) is re-applied on every extraction and survives the 6h reconcile.
    aliases: [{from, to, label}]. Terms are de-duped by canonical id; mentions are repointed."""
    remap: Dict[str, str] = {}
    canon_label: Dict[str, str] = {}
    for a in (aliases or []):
        f, to = a.get("from"), a.get("to")
        if f and to and f != to:
            remap[f] = to
            if a.get("label"):
                canon_label[to] = str(a["label"])[:200]
    if not remap:
        return terms, mentions
    out_terms: List[dict] = []
    seen: set = set()
    for t in terms:
        tid = remap.get(t["id"], t["id"])
        if tid in seen:
            continue
        seen.add(tid)
        out_terms.append({"id": tid, "label": canon_label.get(tid, t.get("label", ""))})
    out_mentions = [{"doc": m["doc"], "term_id": remap.get(m["term_id"], m["term_id"])} for m in mentions]
    return out_terms, out_mentions


def merge_terms(namespace: str, terms: List[dict], mentions: List[dict],
                aliases: List[dict] = None, blocklist: List[str] = None) -> None:
    """Additively MERGE Term nodes + (doc)-[:MENTIONS]->(term) edges (does not clear the graph). Confirmed
    ``aliases`` ([{from, to, label}], atlas #637) fold absorbed terms into their canonical BEFORE writing,
    so approved merges hold across every reconcile. ``blocklist`` (term ids a human REMOVED, atlas #664) are
    dropped BEFORE writing, so a removed term never reappears when its source docs are re-extracted."""
    terms, mentions = _apply_aliases(terms, mentions, aliases)
    blocked = set(blocklist or [])
    if blocked:
        terms = [t for t in terms if t["id"] not in blocked]
        mentions = [m for m in mentions if m["term_id"] not in blocked]
    g = _graph(namespace)
    _ensure_index(g)
    if terms:
        g.query("UNWIND $rows AS r MERGE (t:Entity {id:r.id}) "
                "ON CREATE SET t.ntype='Term', t.label=r.label", {"rows": terms})
    if mentions:
        g.query("UNWIND $rows AS r MATCH (d:Entity {id:r.doc}), (t:Entity {id:r.term_id}) "
                "MERGE (d)-[:REL {rtype:'MENTIONS'}]->(t)", {"rows": mentions})


def apply_merge(namespace: str, from_id: str, into_id: str, canonical_label: str = "") -> Dict[str, int]:
    """Immediately fold Term ``from_id`` into ``into_id`` in the live graph (atlas #637 human-confirmed
    merge): ensure the canonical node exists (label set), repoint every (doc)-[:MENTIONS]->(from) onto it,
    then DETACH DELETE the absorbed node. Idempotent — a second call once ``from_id`` is gone is a no-op."""
    g = _graph(namespace)
    _ensure_index(g)
    g.query("MERGE (t:Entity {id:$id}) SET t.ntype='Term', t.label=$label",
            {"id": into_id, "label": (canonical_label or "")[:200]})
    res = g.query("MATCH (d:Entity)-[:REL {rtype:'MENTIONS'}]->(:Entity {id:$from}) "
                  "MATCH (c:Entity {id:$into}) "
                  "MERGE (d)-[:REL {rtype:'MENTIONS'}]->(c) RETURN count(DISTINCT d)",
                  {"from": from_id, "into": into_id})
    repointed = res.result_set[0][0] if res.result_set else 0
    d = g.query("MATCH (n:Entity {id:$from}) WITH n, count(n) AS c DETACH DELETE n RETURN sum(c)",
                {"from": from_id})
    deleted = d.result_set[0][0] if d.result_set and d.result_set[0][0] else 0
    return {"repointed": repointed, "deleted": deleted}


# ── Rich KG (atlas #671) — the Semantica-extracted typed entity/relation graph, persisted per workspace
# in its OWN namespace (rkg_ws_<id>, separate from the native structural/term graph). Entity nodes are
# SHARED by id so relations connect ACROSS folders; edges carry the source folder so re-scanning a folder
# replaces only its contribution.
def rkg_replace(namespace: str, folder: str, nodes: List[dict], edges: List[dict]) -> Dict[str, int]:
    """Replace one folder's contribution to the workspace rich graph, then prune orphaned nodes."""
    g = _graph(namespace)
    _ensure_index(g)
    g.query("MATCH ()-[r:REL {folder:$f}]->() DELETE r", {"f": str(folder)})
    n_rows = [{"id": str(n["id"]), "label": str(n.get("label", ""))[:200],
               "ntype": str(n.get("type") or "Entity")[:60]} for n in nodes if n.get("id")]
    if n_rows:
        g.query("UNWIND $rows AS r MERGE (n:Entity {id:r.id}) SET n.label=r.label, n.ntype=r.ntype",
                {"rows": n_rows})
    e_rows = [{"s": str(e["source"]), "t": str(e["target"]), "r": str(e.get("type") or "REL")[:80]}
              for e in edges if e.get("source") and e.get("target") and e.get("source") != e.get("target")]
    if e_rows:
        g.query("UNWIND $rows AS r MATCH (a:Entity {id:r.s}), (b:Entity {id:r.t}) "
                "MERGE (a)-[:REL {rtype:r.r, folder:$f}]->(b)", {"rows": e_rows, "f": str(folder)})
    g.query("MATCH (n:Entity) WHERE NOT (n)-[:REL]-() DELETE n")   # prune orphans
    nres = g.query("MATCH (n:Entity) RETURN count(n)")
    eres = g.query("MATCH ()-[r:REL]->() RETURN count(r)")
    return {"nodes": nres.result_set[0][0] if nres.result_set else 0,
            "edges": eres.result_set[0][0] if eres.result_set else 0}


def rkg_neighbors(namespace: str, node_id: str, limit: int = 200) -> Dict[str, Any]:
    """1-hop neighborhood of a node in the workspace rich graph — nodes + directed typed edges (both
    directions), for node-expand + queries. Returns the web GraphView shape ({nodes, relations})."""
    g = _graph(namespace)
    center = g.query("MATCH (a:Entity {id:$id}) RETURN a.label, a.ntype", {"id": node_id})
    out = g.query("MATCH (a:Entity {id:$id})-[r:REL]->(b:Entity) "
                  "RETURN DISTINCT b.id, b.label, b.ntype, r.rtype LIMIT $lim", {"id": node_id, "lim": int(limit)})
    inc = g.query("MATCH (a:Entity {id:$id})<-[r:REL]-(b:Entity) "
                  "RETURN DISTINCT b.id, b.label, b.ntype, r.rtype LIMIT $lim", {"id": node_id, "lim": int(limit)})
    nodes: Dict[str, dict] = {}
    if center.result_set:
        nodes[node_id] = {"text": center.result_set[0][0], "label": center.result_set[0][1]}
    rels: List[dict] = []
    for bid, blab, bnt, rt in (out.result_set or []):
        nodes[bid] = {"text": blab, "label": bnt}
        rels.append({"source": nodes[node_id]["text"] if node_id in nodes else node_id, "relation": rt, "target": blab})
    for bid, blab, bnt, rt in (inc.result_set or []):
        nodes[bid] = {"text": blab, "label": bnt}
        rels.append({"source": blab, "relation": rt, "target": nodes[node_id]["text"] if node_id in nodes else node_id})
    return {"entities": list(nodes.values()), "relations": rels}


def rkg_list_entities(namespace: str, limit: int = 1500) -> List[tuple]:
    """(id, label, degree) for every rich-graph entity, most-connected first — feeds rich dedup
    (atlas #674). Same shape as list_terms so the dedup candidate/adjudication pipeline is reused."""
    g = _graph(namespace)
    res = g.query("MATCH (n:Entity) OPTIONAL MATCH (n)-[r:REL]-() WITH n, count(r) AS deg "
                  "RETURN n.id, n.label, deg ORDER BY deg DESC LIMIT $lim", {"lim": int(limit)})
    return [(r[0], r[1], r[2]) for r in (res.result_set or [])]


def rkg_merge(namespace: str, from_id: str, into_id: str, canonical_label: str = "") -> Dict[str, Any]:
    """Fold rich-graph Entity ``from_id`` into ``into_id`` (atlas #674) — repoint its REL edges (both
    directions, preserving rtype + folder) onto the canonical node, set the canonical label, delete the
    absorbed node. Idempotent once ``from_id`` is gone."""
    g = _graph(namespace)
    _ensure_index(g)
    g.query("MERGE (c:Entity {id:$id}) SET c.label=$label",
            {"id": into_id, "label": (canonical_label or "")[:200]})
    g.query("MATCH (a:Entity {id:$from})-[r:REL]->(x:Entity) WHERE x.id <> $into "
            "MATCH (c:Entity {id:$into}) MERGE (c)-[:REL {rtype:r.rtype, folder:r.folder}]->(x)",
            {"from": from_id, "into": into_id})
    g.query("MATCH (x:Entity)-[r:REL]->(a:Entity {id:$from}) WHERE x.id <> $into "
            "MATCH (c:Entity {id:$into}) MERGE (x)-[:REL {rtype:r.rtype, folder:r.folder}]->(c)",
            {"from": from_id, "into": into_id})
    d = g.query("MATCH (n:Entity {id:$from}) WITH n, count(n) AS c DETACH DELETE n RETURN sum(c)",
                {"from": from_id})
    return {"from_id": from_id, "into_id": into_id,
            "deleted": d.result_set[0][0] if d.result_set and d.result_set[0][0] else 0}


def rkg_search(namespace: str, q: str, limit: int = 20) -> List[dict]:
    """Find entities in the workspace rich graph by label substring (case-insensitive), most-connected
    first (atlas #672) — the entry point for the cross-folder graph explorer."""
    g = _graph(namespace)
    res = g.query(
        "MATCH (n:Entity) WHERE toLower(n.label) CONTAINS $q "
        "OPTIONAL MATCH (n)-[r:REL]-() WITH n, count(r) AS deg "
        "RETURN n.id, n.label, n.ntype, deg ORDER BY deg DESC, n.label LIMIT $lim",
        {"q": (q or "").lower(), "lim": int(limit)})
    return [{"id": r[0], "label": r[1], "type": r[2], "degree": r[3]} for r in (res.result_set or [])]


def delete_term(namespace: str, term_id: str) -> Dict[str, int]:
    """Remove a glossary Term node (atlas #664 human-only removal) — DETACH DELETE drops the node and its
    MENTIONS edges. Idempotent: deleting a missing node is a no-op. The DURABLE record is the persisted
    workspace blocklist (re-applied on every extraction); this is the instant path at removal time."""
    g = _graph(namespace)
    d = g.query("MATCH (n:Entity {id:$id}) WITH n, count(n) AS c DETACH DELETE n RETURN sum(c)",
                {"id": term_id})
    deleted = d.result_set[0][0] if d.result_set and d.result_set[0][0] else 0
    return {"deleted": deleted}


# ── queries ───────────────────────────────────────────────────────────────────────────────────────
def list_terms(namespace: str, min_docs: int = 1, limit: int = 1500) -> List[tuple]:
    """The glossary: (term_id, label, doc_count) for Term nodes mentioned by ≥ min_docs docs, most-
    mentioned first. Feeds dedup candidate generation (atlas #636)."""
    g = _graph(namespace)
    q = ("MATCH (d:Entity)-[:REL {rtype:'MENTIONS'}]->(t:Entity {ntype:'Term'}) "
         "WITH t, count(DISTINCT d) AS docs WHERE docs >= $m "
         "RETURN t.id AS id, t.label AS label, docs ORDER BY docs DESC LIMIT $lim")
    res = g.query(q, {"m": int(min_docs), "lim": int(limit)})
    return [(r[0], r[1], r[2]) for r in (res.result_set or [])]


def shared_mention_docs(namespace: str, id_a: str, id_b: str) -> int:
    """How many docs mention BOTH terms — the evidence a candidate merge is real (atlas #636)."""
    g = _graph(namespace)
    res = g.query("MATCH (d:Entity)-[:REL {rtype:'MENTIONS'}]->(:Entity {id:$a}) "
                  "WHERE (d)-[:REL {rtype:'MENTIONS'}]->(:Entity {id:$b}) RETURN count(DISTINCT d)",
                  {"a": id_a, "b": id_b})
    return res.result_set[0][0] if res.result_set else 0


def shared_mention_doc_ids(namespace: str, id_a: str, id_b: str, limit: int = 50) -> List[tuple]:
    """The actual (doc_node_id, label) of the docs mentioning BOTH terms — so a reviewer can open the
    evidence behind a merge, not just see a count (atlas #684)."""
    g = _graph(namespace)
    res = g.query("MATCH (d:Entity)-[:REL {rtype:'MENTIONS'}]->(:Entity {id:$a}) "
                  "WHERE (d)-[:REL {rtype:'MENTIONS'}]->(:Entity {id:$b}) "
                  "RETURN DISTINCT d.id AS id, d.label AS label LIMIT $lim",
                  {"a": id_a, "b": id_b, "lim": int(limit)})
    return [(r[0], r[1]) for r in (res.result_set or [])]


def term_mention_docs(namespace: str, term_id: str, limit: int = 200) -> List[tuple]:
    """The (doc_node_id, label) of the docs that mention a single Term — so the glossary can show
    WHICH documents a term appears in, not just a count (atlas #693)."""
    g = _graph(namespace)
    res = g.query("MATCH (d:Entity)-[:REL {rtype:'MENTIONS'}]->(:Entity {id:$t}) "
                  "RETURN DISTINCT d.id AS id, d.label AS label LIMIT $lim",
                  {"t": term_id, "lim": int(limit)})
    return [(r[0], r[1]) for r in (res.result_set or [])]


_IMPACT_ITEMS_CAP = 500


def impact(namespace: str, node_id: str, max_depth: int = 6) -> Dict[str, Any]:
    """Blast radius: downstream reachable set from node_id — grouped-by-type counts AND the actual items
    (id/label/type, capped) so a caller can show WHICH items are affected, not just a number (atlas #646)."""
    g = _graph(namespace)
    # Bind the path so we can constrain every hop to a downstream rtype.
    base = (f"MATCH path=(s:Entity {{id:$nid}})-[:REL*1..{int(max_depth)}]->(n:Entity) "
            "WHERE ALL(rel IN relationships(path) WHERE rel.rtype IN $rt) ")
    params = {"nid": node_id, "rt": list(_DOWNSTREAM)}
    cres = g.query(base + "RETURN n.ntype AS type, count(DISTINCT n) AS cnt ORDER BY cnt DESC", params)
    by_type = {row[0]: row[1] for row in (cres.result_set or [])}
    total = sum(by_type.values())
    ires = g.query(base + f"RETURN DISTINCT n.id AS id, n.label AS label, n.ntype AS type "
                          f"ORDER BY type ASC LIMIT {_IMPACT_ITEMS_CAP}", params)
    items = [{"id": r[0], "label": r[1], "type": r[2]} for r in (ires.result_set or [])]
    return {"node_id": node_id, "impacted_total": total, "by_type": by_type,
            "items": items, "items_truncated": len(items) < total}


def provenance(namespace: str, node_id: str, max_depth: int = 5) -> Dict[str, Any]:
    """Why does this node exist? — the upstream ancestry: nodes from which node_id is reachable along
    provenance edges (its containers/specifiers/precedents), nearest first. Returns labeled ancestors so
    a caller can narrate the chain ("this AC belongs to section S of spec D, which traces to decision X")."""
    g = _graph(namespace)
    q = (f"MATCH path=(a:Entity)-[:REL*1..{int(max_depth)}]->(t:Entity {{id:$nid}}) "
         "WHERE ALL(rel IN relationships(path) WHERE rel.rtype IN $rt) "
         "RETURN a.id AS id, a.label AS label, a.ntype AS ntype, min(length(path)) AS depth "
         "ORDER BY depth ASC, ntype ASC LIMIT 50")
    res = g.query(q, {"nid": node_id, "rt": list(_PROVENANCE)})
    ancestors = [{"id": r[0], "label": r[1], "type": r[2], "depth": r[3]} for r in (res.result_set or [])]
    by_type: Dict[str, int] = {}
    for a in ancestors:
        by_type[a["type"]] = by_type.get(a["type"], 0) + 1
    return {"node_id": node_id, "ancestors_total": len(ancestors), "by_type": by_type, "ancestors": ancestors}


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
