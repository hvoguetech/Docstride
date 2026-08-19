"""Persist the last dedup/conflicts scan (atlas): a scan is stored write-through and GET .../last
returns it without recomputing. graph-svc is mocked at the _call seam (no external service in tests)."""

from app.api import graph as graph_api
from app.models.graph_scan import GraphScan


def _with_ws(db, repo, ws):
    repo.workspace_id = ws.id
    db.commit()


def test_dedup_scan_is_stored_and_last_returns_it(client, owner, repo, support_ws, db, monkeypatch):
    _with_ws(db, repo, support_ws)
    monkeypatch.setattr(graph_api, "_require_graph", lambda: None)
    monkeypatch.setattr(graph_api, "_call",
                        lambda path, params: {"suggestions": [{"canonical": "OMS", "confidence": 0.9}]})
    base = f"/api/v1/repos/{owner.username}/{repo.name}/graph"

    # never scanned → last is empty
    assert client.get(f"{base}/dedup/last").json()["ran_at"] is None

    r = client.get(f"{base}/dedup?min_docs=2&limit=50")
    assert r.status_code == 200, r.text
    assert r.json()["suggestions"][0]["canonical"] == "OMS"

    last = client.get(f"{base}/dedup/last").json()
    assert last["ran_at"] is not None
    assert last["ran_by_username"] == owner.username
    assert last["params"] == {"min_docs": 2, "limit": 50}
    assert last["result"]["suggestions"][0]["canonical"] == "OMS"

    # only the LATEST run is kept (upsert, not append)
    monkeypatch.setattr(graph_api, "_call", lambda path, params: {"suggestions": []})
    client.get(f"{base}/dedup?min_docs=3&limit=10")
    assert (db.query(GraphScan)
            .filter(GraphScan.workspace_id == support_ws.id, GraphScan.kind == "dedup").count()) == 1
    latest = client.get(f"{base}/dedup/last").json()
    assert latest["result"]["suggestions"] == [] and latest["params"] == {"min_docs": 3, "limit": 10}


def test_conflicts_scan_is_stored_and_last_returns_it(client, owner, repo, support_ws, db, monkeypatch):
    _with_ws(db, repo, support_ws)
    monkeypatch.setattr(graph_api, "_require_graph", lambda: None)
    monkeypatch.setattr(graph_api, "_call_post",
                        lambda path, payload: {"conflicts": [{"term": "SLA", "band": "high"}]})
    # conflicts ships workspace doc texts — stub the extractors so no real docs are needed
    monkeypatch.setattr(graph_api.semantica_ingest, "extract_doc_texts", lambda db, ws: [])
    monkeypatch.setattr(graph_api.semantica_ingest, "workspace_resolution_ids", lambda db, ws: [])
    base = f"/api/v1/repos/{owner.username}/{repo.name}/graph"

    r = client.get(f"{base}/conflicts?min_docs=2&limit=50")
    assert r.status_code == 200, r.text
    last = client.get(f"{base}/conflicts/last").json()
    assert last["ran_at"] is not None
    assert last["result"]["conflicts"][0]["term"] == "SLA"


def test_workspace_scoped_dedup_stores_and_last_returns_it(client, owner, support_ws, db, monkeypatch):
    """The glossary panel is workspace-first (atlas #644) — it hits /workspaces/{slug}/graph/dedup."""
    monkeypatch.setattr(graph_api, "_require_graph", lambda: None)
    monkeypatch.setattr(graph_api, "_call", lambda path, params: {"suggestions": [{"canonical": "OMS"}]})
    base = f"/api/v1/workspaces/{support_ws.slug}/graph"

    assert client.get(f"{base}/dedup/last").json()["ran_at"] is None
    assert client.get(f"{base}/dedup").status_code == 200
    last = client.get(f"{base}/dedup/last").json()
    assert last["ran_at"] is not None
    assert last["ran_by_username"] == owner.username
    assert last["result"]["suggestions"][0]["canonical"] == "OMS"
