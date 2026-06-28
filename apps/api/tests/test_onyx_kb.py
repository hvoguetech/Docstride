"""KnowledgeHub (Onyx) — ingest, query, per-customer isolation, gating, endpoints."""

import pytest

from app.core.config import settings
from app.models.support import SupportCustomer, SupportTicket
from app.services import onyx


@pytest.fixture()
def onyx_on(monkeypatch):
    monkeypatch.setattr(settings, "ONYX_API_KEY", "onyx_test_key")
    monkeypatch.setattr(settings, "ONYX_ENABLED", True)


def test_disabled_without_key():
    assert onyx.is_enabled() is False
    assert onyx.ingest_document("c1", doc_id="d", title="t", text="x") is False
    assert onyx.query("c1", "q") is None


def test_ingest_tags_customer_document_set(onyx_on, monkeypatch):
    captured = {}
    monkeypatch.setattr(onyx, "_post", lambda path, payload: captured.update(path=path, payload=payload) or {})
    ok = onyx.ingest_document("cust-42", doc_id="ticket-1", title="CSV broken", text="body",
                              extra_metadata={"channel": "slack"})
    assert ok is True
    assert captured["payload"]["document_set"] == "cust-cust-42"
    assert captured["payload"]["document"]["metadata"]["customer_id"] == "cust-42"
    assert captured["payload"]["document"]["metadata"]["channel"] == "slack"


def test_query_is_isolated_to_customer_set(onyx_on, monkeypatch):
    captured = {}
    monkeypatch.setattr(onyx, "_post",
                        lambda path, payload: captured.update(payload=payload) or
                        {"answer": "reset your token", "citation_info": [{"document_id": "ticket-9"}]})
    res = onyx.query("A", "how do I fix login")
    assert res["answer"] == "reset your token"
    assert res["citations"] == [{"document_id": "ticket-9"}]
    sets = captured["payload"]["search_filters"]["document_set"]
    assert "cust-A" in sets and settings.ONYX_ORG_DOCUMENT_SET in sets
    assert "cust-B" not in sets   # never another customer's set


# --- endpoints ---

@pytest.fixture()
def customer(db, support_ws):
    c = SupportCustomer(name="Acme", workspace_id=support_ws.id)
    db.add(c)
    db.flush()
    return c


def test_kb_query_endpoint_disabled_without_key(client, db, support_ws, customer):
    resp = client.get(f"/api/v1/workspaces/{support_ws.slug}/support/customers/{customer.id}/kb/query?q=hello")
    assert resp.status_code == 200
    assert resp.json()["enabled"] is False


def test_kb_query_endpoint_returns_answer(client, db, support_ws, customer, onyx_on, monkeypatch):
    monkeypatch.setattr(onyx, "_post",
                        lambda path, payload: {"answer": "do X", "citation_info": []})
    resp = client.get(f"/api/v1/workspaces/{support_ws.slug}/support/customers/{customer.id}/kb/query?q=how")
    assert resp.status_code == 200
    body = resp.json()
    assert body["enabled"] is True and body["answer"] == "do X"


def test_resolving_ticket_updates_status(client, db, support_ws, customer):
    t = SupportTicket(customer_id=customer.id, channel="slack", source_message_id="r-1",
                      body_normalized="broken", status="open")
    db.add(t)
    db.flush()
    resp = client.patch(f"/api/v1/workspaces/{support_ws.slug}/support/tickets/{t.id}",
                        json={"status": "resolved"})
    assert resp.status_code == 200
    assert resp.json()["status"] == "resolved"


# --- ingestion endpoints ---

def test_kb_ingest_document_disabled_without_key(client, db, support_ws, customer):
    resp = client.post(
        f"/api/v1/workspaces/{support_ws.slug}/support/customers/{customer.id}/kb/documents",
        json={"title": "Reset guide", "text": "Click reset."})
    assert resp.status_code == 201
    assert resp.json()["enabled"] is False


def test_kb_ingest_document_pushes_to_customer_set(client, db, support_ws, customer, onyx_on, monkeypatch):
    captured = {}
    monkeypatch.setattr(onyx, "_post",
                        lambda path, payload: captured.update(path=path, payload=payload) or {})
    resp = client.post(
        f"/api/v1/workspaces/{support_ws.slug}/support/customers/{customer.id}/kb/documents",
        json={"title": "Reset guide", "text": "Click reset.", "doc_id": "kb-1"})
    assert resp.status_code == 201
    body = resp.json()
    assert body["enabled"] is True and body["ingested"] is True and body["doc_id"] == "kb-1"
    assert captured["path"].endswith("/ingestion")
    assert captured["payload"]["document_set"] == onyx.customer_document_set(customer.id)
    assert captured["payload"]["document"]["metadata"]["kind"] == "kb_article"


def test_ticket_ingest_endpoint_when_disabled(client, db, support_ws, customer):
    t = SupportTicket(customer_id=customer.id, channel="slack", source_message_id="ing-1",
                      body_normalized="broken", status="open")
    db.add(t)
    db.flush()
    resp = client.post(f"/api/v1/workspaces/{support_ws.slug}/support/tickets/{t.id}/ingest")
    assert resp.status_code == 202
    assert resp.json()["enabled"] is False
