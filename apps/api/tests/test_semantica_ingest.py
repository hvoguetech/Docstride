"""Atlas-mediated Semantica ingest — extraction + namespace isolation + gating (atlas #620)."""
from __future__ import annotations

from app.models.workspace import Workspace
from app.services import semantica_ingest


def _ws(db, owner, repo):
    ws = Workspace(name="Sem WS", slug=f"sem-{owner.id.hex[:8]}", owner_id=owner.id)
    db.add(ws); db.flush()
    repo.workspace_id = ws.id
    db.flush()
    return ws


def test_extract_dry_run_and_isolation(db, owner, repo, make_spec_doc, make_issue):
    ws = _ws(db, owner, repo)
    doc = make_spec_doc(); doc.workspace_id = ws.id
    make_issue()
    db.flush()

    res = semantica_ingest.reindex_workspace(db, str(ws.id))
    assert res["status"] == "dry_run"                     # disabled by default → no push
    assert res["namespace"] == f"ws_{ws.id}"
    assert res["nodes"] >= 2 and res["edges"] >= 0

    nodes, edges = semantica_ingest.extract_workspace_spine(db, str(ws.id))
    types = {n["type"] for n in nodes}
    assert "Doc" in types and "Issue" in types
    # tenant isolation: every id (nodes + edge endpoints) is namespaced to this workspace
    ns = f"ws_{ws.id}:"
    assert all(n["id"].startswith(ns) for n in nodes)
    assert all(e["source"].startswith(ns) and e["target"].startswith(ns) for e in edges)


def test_entity_delta_doc(db, owner, repo, make_spec_doc):
    """Doc delta (atlas #631): keeps the Doc node (so issue→doc SPECIFIED_BY survives), prunes+rebuilds
    the section/AC subtree, and resets the doc's MENTIONS so terms are refreshed cleanly."""
    ws = _ws(db, owner, repo)
    doc = make_spec_doc(); doc.workspace_id = ws.id
    db.flush()
    ns = f"ws_{ws.id}"

    delta = semantica_ingest.extract_entity_delta(db, str(ws.id), "doc", str(doc.id))
    assert delta["status"] == "ok"
    doc_id = f"{ns}:{doc.id}"
    assert any(n["id"] == doc_id and n["type"] == "Doc" for n in delta["nodes"])   # authoritative, not stub
    assert any(p["root_id"] == doc_id and "HAS_SECTION" in p["via_rtypes"] for p in delta["prune"])
    assert any(r["id"] == doc_id and r["rtype"] == "MENTIONS" for r in delta["resets"])
    # everything stays namespaced to this tenant
    assert all(n["id"].startswith(ns + ":") for n in delta["nodes"] + delta["stub_nodes"])


def test_entity_delta_issue_scoped_resets(db, owner, repo, make_issue):
    """Issue delta resets only edges the issue OWNS, and the inbound LINKED_TO reset is scoped to PR so
    it can't drop doc-owned Section/AC→Issue LINKED_TO edges."""
    ws = _ws(db, owner, repo)
    issue = make_issue(); db.flush()
    delta = semantica_ingest.extract_entity_delta(db, str(ws.id), "issue", str(issue.id))
    assert delta["status"] == "ok"
    iid = f"ws_{ws.id}:{issue.id}"
    assert any(n["id"] == iid and n["type"] == "Issue" for n in delta["nodes"])
    resets = {(r["rtype"], r["dir"], r.get("peer_ntype")) for r in delta["resets"]}
    assert ("SPECIFIED_BY", "out", None) in resets
    assert ("WORKS_ON", "in", None) in resets
    assert ("LINKED_TO", "in", "PR") in resets           # scoped → doc-owned LINKED_TO untouched


def test_entity_delta_gone(db, owner, repo):
    """A vanished entity → status 'gone' + its node queued for deletion."""
    import uuid
    ws = _ws(db, owner, repo)
    missing = str(uuid.uuid4())
    delta = semantica_ingest.extract_entity_delta(db, str(ws.id), "issue", missing)
    assert delta["status"] == "gone"
    assert delta["delete_node_ids"] == [f"ws_{ws.id}:{missing}"]


def test_reindex_entity_dry_run(db, owner, repo, make_issue):
    ws = _ws(db, owner, repo)
    issue = make_issue(); db.flush()
    res = semantica_ingest.reindex_entity(db, str(ws.id), "issue", str(issue.id))
    assert res["status"] == "dry_run"                      # disabled by default → no push
    assert res["kind"] == "issue"


def test_reindex_endpoint_superadmin_only(client, db, owner, repo, make_issue):
    ws = _ws(db, owner, repo)
    make_issue(); db.flush()
    url = f"/api/v1/admin/semantica/reindex/{ws.id}"

    assert client.post(url).status_code == 403          # default user is not superadmin
    owner.is_superadmin = True; db.flush()
    r = client.post(url)
    assert r.status_code == 200 and r.json()["status"] == "dry_run"
