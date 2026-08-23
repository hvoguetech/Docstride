"""Rich KG (beta, atlas) — the additive Semantica-backed typed entity/relation extraction endpoint,
mocked at the semantica_ingest seam (no external service in tests). Opt-in: 503 when unconfigured."""

from app.api import graph as graph_api
from app.models.workspace import Workspace


def _ws(db, owner):
    ws = Workspace(name="R WS", slug=f"r-{owner.id.hex[:8]}", owner_id=owner.id)
    db.add(ws); db.flush()
    return ws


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
