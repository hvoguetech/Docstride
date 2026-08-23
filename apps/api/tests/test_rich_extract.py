"""Rich KG (beta, atlas) — the additive Semantica-backed typed entity/relation extraction endpoint,
mocked at the semantica_ingest seam (no external service in tests). Opt-in: 503 when unconfigured."""

import uuid as _uuid

from app.api import graph as graph_api
from app.api.folders import folder_ltree_label
from app.models.workspace import Workspace
from app.models.document import Folder, Document, DocumentRevision


def _ws(db, owner):
    ws = Workspace(name="R WS", slug=f"r-{owner.id.hex[:8]}", owner_id=owner.id)
    db.add(ws); db.flush()
    return ws


def _folder_with_doc(db, ws, owner, body_text):
    fid = _uuid.uuid4()
    f = Folder(id=fid, workspace_id=ws.id, parent_id=None, name="docs",
               path=folder_ltree_label("docs", fid))
    db.add(f); db.flush()
    d = Document(workspace_id=ws.id, title="spec", author_id=owner.id, folder_id=f.id)
    db.add(d); db.flush()
    r = DocumentRevision(document_id=d.id, revision_number=1, editor_id=owner.id, title="spec",
                         content_json={"type": "doc"}, content_html="", content_text=body_text)
    db.add(r); db.flush()
    d.current_revision_id = r.id; db.flush()
    return f


def test_rich_extract_503_when_unconfigured(client, db, owner, monkeypatch):
    ws = _ws(db, owner)
    monkeypatch.setattr(graph_api.settings, "SEMANTICA_SVC_URL", None, raising=False)
    r = client.post(f"/api/v1/workspaces/{ws.slug}/graph/rich-extract",
                    json={"text": "OMS integrates with Inventory."})
    assert r.status_code == 503


def test_rich_extract_returns_typed_entities_and_relations(client, db, owner, monkeypatch):
    ws = _ws(db, owner)
    monkeypatch.setattr(graph_api.settings, "SEMANTICA_SVC_URL", "http://semantica", raising=False)
    monkeypatch.setattr(graph_api.semantica_ingest, "semantica_svc_extract",
        lambda text, **k: {
            "entities": [{"text": "OMS", "label": "PRODUCT", "confidence": 0.95},
                         {"text": "OMS", "label": "PRODUCT"}],            # duplicate → collapsed
            "relations": [{"source": {"text": "OMS", "label": "PRODUCT"}, # nested dict source/target
                           "relation": "integrates_with",
                           "target": {"text": "Inventory Service"}, "confidence": 0.9}]})
    r = client.post(f"/api/v1/workspaces/{ws.slug}/graph/rich-extract",
                    json={"text": "OMS integrates with Inventory Service."})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["docs_scanned"] == 1
    assert len(d["entities"]) == 1 and d["entities"][0]["label"] == "PRODUCT"     # deduped by (text,label)
    assert d["relations"] == [{"source": "OMS", "relation": "integrates_with",
                               "target": "Inventory Service", "confidence": 0.9}]  # nested → flattened


def test_rich_extract_sends_default_ontology(client, db, owner, monkeypatch):
    """By default the endpoint drives extraction with the product ontology (schema-guided recall)."""
    ws = _ws(db, owner)
    monkeypatch.setattr(graph_api.settings, "SEMANTICA_SVC_URL", "http://semantica", raising=False)
    seen = {}
    monkeypatch.setattr(graph_api.semantica_ingest, "semantica_svc_extract",
        lambda text, **k: (seen.update(k) or {"entities": [], "relations": []}))
    r = client.post(f"/api/v1/workspaces/{ws.slug}/graph/rich-extract", json={"text": "An order has states."})
    assert r.status_code == 200, r.text
    assert "State" in (seen.get("entity_types") or []) and "has_state" in (seen.get("relation_types") or [])
    # explicit override is honored
    seen.clear()
    r2 = client.post(f"/api/v1/workspaces/{ws.slug}/graph/rich-extract",
                     json={"text": "x", "entity_types": ["Widget"], "relation_types": ["uses"]})
    assert r2.status_code == 200
    assert seen.get("entity_types") == ["Widget"] and seen.get("relation_types") == ["uses"]


def test_rich_scan_persists_and_get_returns_it(client, db, owner, monkeypatch):
    ws = _ws(db, owner)
    f = _folder_with_doc(db, ws, owner, "An order has states Created and Paid.")
    monkeypatch.setattr(graph_api.settings, "SEMANTICA_SVC_URL", "http://semantica", raising=False)
    monkeypatch.setattr(graph_api.semantica_ingest, "semantica_svc_extract",
        lambda text, **k: {"entities": [{"text": "Order", "label": "Product"},
                                        {"text": "Created", "label": "State"}],
                           "relations": [{"subject": {"text": "Order"}, "predicate": "has_state",
                                          "object": {"text": "Created"}}]})
    r = client.post(f"/api/v1/workspaces/{ws.slug}/graph/rich-scan", json={"folder_id": str(f.id)})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["saved"] is True and d["doc_count"] == 1
    assert any(rel["relation"] == "has_state" for rel in d["relations"])
    # persisted → GET returns it (no recompute, no SEMANTICA_SVC_URL needed)
    g = client.get(f"/api/v1/workspaces/{ws.slug}/graph/rich-scan?folder_id={f.id}").json()
    assert g["saved"] is True and len(g["relations"]) == 1 and g["ran_at"]


def test_rich_scan_get_unsaved(client, db, owner):
    ws = _ws(db, owner)
    f = _folder_with_doc(db, ws, owner, "x")
    g = client.get(f"/api/v1/workspaces/{ws.slug}/graph/rich-scan?folder_id={f.id}").json()
    assert g["saved"] is False and g["relations"] == []


def test_rich_scan_pushes_to_graph(client, db, owner, monkeypatch):
    ws = _ws(db, owner)
    f = _folder_with_doc(db, ws, owner, "OMS integrates with Inventory.")
    monkeypatch.setattr(graph_api.settings, "SEMANTICA_SVC_URL", "http://semantica", raising=False)
    monkeypatch.setattr(graph_api.settings, "GRAPH_SVC_URL", "http://graph", raising=False)
    monkeypatch.setattr(graph_api.semantica_ingest, "semantica_svc_extract",
        lambda text, **k: {"entities": [{"text": "OMS", "label": "Product"}, {"text": "Inventory", "label": "Service"}],
                           "relations": [{"subject": {"text": "OMS"}, "predicate": "integrates_with",
                                          "object": {"text": "Inventory"}}]})
    cap = {}
    monkeypatch.setattr(graph_api.semantica_ingest, "rkg_replace",
        lambda ns, folder, nodes, edges: (cap.update(ns=ns, folder=folder, nodes=nodes, edges=edges)
                                          or {"nodes": len(nodes), "edges": len(edges)}))
    r = client.post(f"/api/v1/workspaces/{ws.slug}/graph/rich-scan", json={"folder_id": str(f.id)})
    assert r.status_code == 200, r.text
    assert cap["ns"] == f"rkg_ws_{ws.id}" and cap["folder"] == str(f.id)
    assert any(n["id"] == "oms" for n in cap["nodes"])                                   # ids are slugged
    assert any(e["source"] == "oms" and e["type"] == "integrates_with" and e["target"] == "inventory"
               for e in cap["edges"])


def test_rich_neighbors(client, db, owner, monkeypatch):
    ws = _ws(db, owner)
    monkeypatch.setattr(graph_api.settings, "GRAPH_SVC_URL", "http://graph", raising=False)
    monkeypatch.setattr(graph_api.semantica_ingest, "rkg_neighbors",
        lambda ns, node_id, limit: {"entities": [{"text": "OMS", "label": "Product"},
                                                 {"text": "Inventory", "label": "Service"}],
                                    "relations": [{"source": "OMS", "relation": "integrates_with", "target": "Inventory"}]})
    r = client.get(f"/api/v1/workspaces/{ws.slug}/graph/rich-neighbors?node=OMS")
    assert r.status_code == 200, r.text
    d = r.json()
    assert len(d["entities"]) == 2 and d["relations"][0]["relation"] == "integrates_with"


def test_rich_search(client, db, owner, monkeypatch):
    ws = _ws(db, owner)
    monkeypatch.setattr(graph_api.settings, "GRAPH_SVC_URL", "http://graph", raising=False)
    monkeypatch.setattr(graph_api.semantica_ingest, "rkg_search",
        lambda ns, q, limit: {"results": [{"id": "oms", "label": "OMS", "type": "Product", "degree": 3}]})
    r = client.get(f"/api/v1/workspaces/{ws.slug}/graph/rich-search?q=om")
    assert r.status_code == 200, r.text
    assert r.json()["results"][0]["label"] == "OMS"
    # blank query short-circuits to empty (no graph-svc call)
    assert client.get(f"/api/v1/workspaces/{ws.slug}/graph/rich-search?q=").json()["results"] == []


def test_rich_dedup(client, db, owner, monkeypatch):
    ws = _ws(db, owner)
    monkeypatch.setattr(graph_api.settings, "GRAPH_SVC_URL", "http://graph", raising=False)
    cap = {}
    monkeypatch.setattr(graph_api.semantica_ingest, "rkg_dedup",
        lambda ns, params: (cap.update(ns=ns, params=params) or {"suggestions": [
            {"a": {"id": "oms", "label": "OMS"},
             "b": {"id": "order-management-system", "label": "Order Management System"},
             "canonical": "Order Management System", "confidence": 0.95, "band": "high"}], "count": 1}))
    r = client.get(f"/api/v1/workspaces/{ws.slug}/graph/rich-dedup")
    assert r.status_code == 200, r.text
    assert cap["ns"] == f"rkg_ws_{ws.id}" and "confidence_floor" in cap["params"]   # #638 policy applied
    assert r.json()["suggestions"][0]["canonical"] == "Order Management System"


def test_rich_merge_human_only(client, db, owner, agent_user, monkeypatch):
    ws = _ws(db, owner)
    monkeypatch.setattr(graph_api.settings, "GRAPH_SVC_URL", "http://graph", raising=False)
    client.set_user(agent_user)
    r = client.post(f"/api/v1/workspaces/{ws.slug}/graph/rich-merge", json={"from_id": "a", "into_id": "b"})
    assert r.status_code == 403


def test_rich_merge(client, db, owner, monkeypatch):
    ws = _ws(db, owner)
    monkeypatch.setattr(graph_api.settings, "GRAPH_SVC_URL", "http://graph", raising=False)
    cap = {}
    monkeypatch.setattr(graph_api.semantica_ingest, "rkg_merge",
        lambda ns, f, i, c: (cap.update(f=f, i=i, c=c) or {"from_id": f, "into_id": i, "deleted": 1}))
    r = client.post(f"/api/v1/workspaces/{ws.slug}/graph/rich-merge",
                    json={"from_id": "oms", "into_id": "order-management-system", "canonical": "Order Management System"})
    assert r.status_code == 200, r.text
    assert cap["f"] == "oms" and cap["i"] == "order-management-system" and cap["c"] == "Order Management System"
