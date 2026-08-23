"""Durable glossary term removal + blocklist (atlas #664): remove deletes the authored definition + the
live graph node and blocklists the term so re-extraction won't bring it back; browse-all merges
extracted ∪ authored minus blocked; un-block frees it; removal is human-only."""

from app.api import graph as graph_api
from app.models.workspace import Workspace
from app.models.term_definition import TermDefinition
from app.models.term_blocklist import TermBlocklist
from app.services import semantica_ingest


def _ws(db, owner):
    ws = Workspace(name="G WS", slug=f"g-{owner.id.hex[:8]}", owner_id=owner.id)
    db.add(ws); db.flush()
    return ws


def test_remove_deletes_definition_and_blocklists(client, db, owner, monkeypatch):
    ws = _ws(db, owner)
    tid = semantica_ingest.term_id_for(str(ws.id), "OMS")
    db.add(TermDefinition(workspace_id=ws.id, term_id=tid, label="OMS", definition="x",
                          status="suggested", authored_by=owner.id)); db.flush()
    monkeypatch.setattr(graph_api.settings, "GRAPH_SVC_URL", "http://graph", raising=False)
    seen = {}
    monkeypatch.setattr(graph_api.semantica_ingest, "graph_delete_term",
                        lambda ns, term_id: seen.update(ns=ns, term_id=term_id) or {"deleted": 1})
    r = client.post(f"/api/v1/workspaces/{ws.slug}/graph/terms/remove", json={"term_id": tid, "label": "OMS"})
    assert r.status_code == 200, r.text
    assert seen["term_id"] == tid                             # live graph node purged
    assert db.query(TermDefinition).filter(TermDefinition.workspace_id == ws.id,
                                           TermDefinition.term_id == tid).first() is None
    b = db.query(TermBlocklist).filter(TermBlocklist.workspace_id == ws.id,
                                       TermBlocklist.term_id == tid).first()
    assert b is not None and b.label == "OMS"
    # durable: workspace_blocklist feeds every /extract-terms so it won't reappear
    assert tid in semantica_ingest.workspace_blocklist(db, str(ws.id))


def test_remove_is_idempotent(client, db, owner, monkeypatch):
    ws = _ws(db, owner)
    tid = semantica_ingest.term_id_for(str(ws.id), "SLA")
    monkeypatch.setattr(graph_api.settings, "GRAPH_SVC_URL", "http://graph", raising=False)
    monkeypatch.setattr(graph_api.semantica_ingest, "graph_delete_term", lambda ns, term_id: {"deleted": 0})
    for _ in range(2):
        assert client.post(f"/api/v1/workspaces/{ws.slug}/graph/terms/remove",
                           json={"term_id": tid, "label": "SLA"}).status_code == 200
    assert db.query(TermBlocklist).filter(TermBlocklist.workspace_id == ws.id,
                                          TermBlocklist.term_id == tid).count() == 1


def test_terms_all_merges_and_excludes_blocked(client, db, owner, monkeypatch):
    ws = _ws(db, owner)
    tid_a = semantica_ingest.term_id_for(str(ws.id), "OMS")     # authored + extracted
    tid_b = semantica_ingest.term_id_for(str(ws.id), "WMS")     # extracted only
    tid_x = semantica_ingest.term_id_for(str(ws.id), "junk")    # blocked
    db.add(TermDefinition(workspace_id=ws.id, term_id=tid_a, label="OMS", definition="d",
                          status="verified", authored_by=owner.id))
    db.add(TermBlocklist(workspace_id=ws.id, term_id=tid_x, label="junk", blocked_by=owner.id)); db.flush()
    monkeypatch.setattr(graph_api.settings, "GRAPH_SVC_URL", "http://graph", raising=False)
    monkeypatch.setattr(graph_api.semantica_ingest, "graph_get",
                        lambda path, params: {"terms": [
                            {"term_id": tid_a, "label": "OMS", "doc_count": 5},
                            {"term_id": tid_b, "label": "WMS", "doc_count": 3},
                            {"term_id": tid_x, "label": "junk", "doc_count": 1}]})
    r = client.get(f"/api/v1/workspaces/{ws.slug}/graph/terms/all")
    assert r.status_code == 200, r.text
    terms = {t["term_id"]: t for t in r.json()["terms"]}
    assert tid_x not in terms                                   # blocked term is hidden
    assert terms[tid_a]["status"] == "verified" and terms[tid_a]["has_definition"] is True
    assert terms[tid_b]["status"] == "extracted" and terms[tid_b]["has_definition"] is False


def test_unblock_removes_row(client, db, owner):
    ws = _ws(db, owner)
    tid = semantica_ingest.term_id_for(str(ws.id), "OMS")
    db.add(TermBlocklist(workspace_id=ws.id, term_id=tid, label="OMS", blocked_by=owner.id)); db.flush()
    r = client.delete(f"/api/v1/workspaces/{ws.slug}/graph/blocklist/{tid}")
    assert r.status_code == 200, r.text
    assert db.query(TermBlocklist).filter(TermBlocklist.workspace_id == ws.id,
                                          TermBlocklist.term_id == tid).first() is None


def test_remove_is_human_only(client, db, owner, agent_user):
    ws = _ws(db, owner)
    client.set_user(agent_user)
    tid = semantica_ingest.term_id_for(str(ws.id), "OMS")
    r = client.post(f"/api/v1/workspaces/{ws.slug}/graph/terms/remove", json={"term_id": tid, "label": "OMS"})
    assert r.status_code == 403
