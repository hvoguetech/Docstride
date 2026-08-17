"""Graph query surface — repo-scoped proxy over graph-svc (atlas #625)."""
from __future__ import annotations

from app.core.config import settings
from app.models.workspace import Workspace
from app.services import semantica_ingest


def _ws(db, owner, repo):
    ws = Workspace(name="G WS", slug=f"g-{owner.id.hex[:8]}", owner_id=owner.id)
    db.add(ws); db.flush()
    repo.workspace_id = ws.id; db.flush()
    return ws


def _url(owner, repo, path):
    return f"/api/v1/repos/{owner.username}/{repo.name}/graph/{path}"


def test_graph_requires_config(client, db, owner, repo, monkeypatch):
    _ws(db, owner, repo)
    monkeypatch.setattr(settings, "GRAPH_SVC_URL", None)
    assert client.get(_url(owner, repo, "coverage")).status_code == 503   # not configured


def test_graph_coverage_ok(client, db, owner, repo, monkeypatch):
    ws = _ws(db, owner, repo)
    monkeypatch.setattr(settings, "GRAPH_SVC_URL", "https://graph-svc.example")
    calls = {}

    def fake_get(path, params):
        calls.update(path=path, params=params)
        return {"namespace": params["namespace"], "coverage_gaps": {"acs_without_test": 3}}

    monkeypatch.setattr(semantica_ingest, "graph_get", fake_get)
    r = client.get(_url(owner, repo, "coverage"))
    assert r.status_code == 200
    assert calls["path"] == "/coverage"
    assert calls["params"]["namespace"] == f"ws_{ws.id}"          # tenant-scoped


def test_graph_impact_needs_ref(client, db, owner, repo, monkeypatch):
    _ws(db, owner, repo)
    monkeypatch.setattr(settings, "GRAPH_SVC_URL", "https://graph-svc.example")
    monkeypatch.setattr(semantica_ingest, "graph_get", lambda p, q: {"ok": True})
    assert client.get(_url(owner, repo, "impact")).status_code == 422  # no node ref


def test_graph_dedup_proxy(client, db, owner, repo, monkeypatch):
    ws = _ws(db, owner, repo)
    monkeypatch.setattr(settings, "GRAPH_SVC_URL", "https://graph-svc.example")
    seen = {}
    monkeypatch.setattr(semantica_ingest, "graph_get",
                        lambda p, q: (seen.update(path=p, params=q) or
                                      {"namespace": q["namespace"], "suggestions": [], "count": 0}))
    r = client.get(_url(owner, repo, "dedup"), params={"min_docs": 3})
    assert r.status_code == 200
    assert seen["path"] == "/dedup/suggest"
    assert seen["params"]["min_docs"] == 3
    assert seen["params"]["namespace"] == f"ws_{ws.id}"


def test_graph_impact_by_issue_resolves_node(client, db, owner, repo, make_issue, monkeypatch):
    ws = _ws(db, owner, repo)
    issue = make_issue(); db.flush()
    monkeypatch.setattr(settings, "GRAPH_SVC_URL", "https://graph-svc.example")
    seen = {}
    monkeypatch.setattr(semantica_ingest, "graph_get",
                        lambda p, q: (seen.update(q) or {"impacted_total": 0, "by_type": {}}))
    r = client.get(_url(owner, repo, "impact"), params={"issue_number": issue.number})
    assert r.status_code == 200
    assert seen["node_id"] == f"ws_{ws.id}:{issue.id}"           # friendly ref → namespaced node id
