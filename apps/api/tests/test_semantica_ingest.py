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


def test_reindex_endpoint_superadmin_only(client, db, owner, repo, make_issue):
    ws = _ws(db, owner, repo)
    make_issue(); db.flush()
    url = f"/api/v1/admin/semantica/reindex/{ws.id}"

    assert client.post(url).status_code == 403          # default user is not superadmin
    owner.is_superadmin = True; db.flush()
    r = client.post(url)
    assert r.status_code == 200 and r.json()["status"] == "dry_run"
