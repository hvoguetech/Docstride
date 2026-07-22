"""Dedup pipeline — pgvector ANN + (mocked) adjudication → decision branches (FR-2.x)."""

import json

import pytest

from app.models.support import SupportCustomer, SupportTicket, EMBEDDING_DIM
from app.services import dedup


@pytest.fixture(autouse=True)
def _openai_key(monkeypatch):
    """A platform OpenAI key makes the 'dedup' stage resolvable (transition fallback) so
    adjudication runs; embedding is mocked per-test."""
    from app.core.config import settings
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "test-openai", raising=False)


def _vec(i: int):
    """A unit basis vector — cosine sim is 1.0 with itself, 0.0 with a different index."""
    v = [0.0] * EMBEDDING_DIM
    v[i] = 1.0
    return v


@pytest.fixture()
def customers(db):
    a = SupportCustomer(name="Acme")
    b = SupportCustomer(name="Beta")
    db.add_all([a, b])
    db.flush()
    return a, b


def _candidate(db, customer, vec, body="the csv export is broken", status="open"):
    t = SupportTicket(customer_id=customer.id, channel="slack",
                      source_message_id=f"cand-{vec.index(1.0)}", body_normalized=body,
                      status=status, embedding=vec, embedding_model="test",
                      content_hash="x")
    db.add(t)
    db.flush()
    return t


def _incoming(db, customer, body="csv export broken", msg="new-1"):
    t = SupportTicket(customer_id=customer.id, channel="slack", source_message_id=msg,
                      body_normalized=body, status="open")
    db.add(t)
    db.flush()
    return t


def test_new_when_nothing_similar(db, customers, monkeypatch):
    a, _ = customers
    _candidate(db, a, _vec(5))                      # orthogonal to the incoming vector
    incoming = _incoming(db, a)
    monkeypatch.setattr(dedup, "embed", lambda text: _vec(0))
    monkeypatch.setattr(dedup, "adjudicate", lambda s, u, **k: pytest.fail("should not adjudicate"))
    res = dedup.run_dedup(db, incoming.id)
    assert res["decision"] == "new"


def test_same_customer_duplicate(db, customers, monkeypatch):
    a, _ = customers
    cand = _candidate(db, a, _vec(0))
    incoming = _incoming(db, a)
    monkeypatch.setattr(dedup, "embed", lambda text: _vec(0))   # identical → sim 1.0
    monkeypatch.setattr(dedup, "adjudicate",
                        lambda s, u, **k: json.dumps({"match_ticket_id": str(cand.id), "confidence": 0.95}))
    res = dedup.run_dedup(db, incoming.id)
    assert res["decision"] == "same_customer_dup"
    db.refresh(incoming)
    assert str(incoming.dedup_matched_ticket_id) == str(cand.id)
    assert incoming.status == "closed"             # already reported by this customer
    assert str(incoming.parent_ticket_id) == str(cand.id)


def test_cross_customer_link(db, customers, monkeypatch):
    a, b = customers
    cand = _candidate(db, a, _vec(0))
    incoming = _incoming(db, b)                     # different customer
    monkeypatch.setattr(dedup, "embed", lambda text: _vec(0))
    monkeypatch.setattr(dedup, "adjudicate",
                        lambda s, u, **k: json.dumps({"match_ticket_id": str(cand.id), "confidence": 0.92}))
    res = dedup.run_dedup(db, incoming.id)
    assert res["decision"] == "cross_customer_link"
    db.refresh(incoming)
    assert str(incoming.parent_ticket_id) == str(cand.id)
    assert incoming.status == "open"               # NOT closed — it's a real new report


def test_medium_confidence_routes_to_review(db, customers, monkeypatch):
    a, _ = customers
    cand = _candidate(db, a, _vec(0))
    incoming = _incoming(db, a)
    monkeypatch.setattr(dedup, "embed", lambda text: _vec(0))
    monkeypatch.setattr(dedup, "adjudicate",
                        lambda s, u, **k: json.dumps({"match_ticket_id": str(cand.id), "confidence": 0.5}))
    res = dedup.run_dedup(db, incoming.id)
    assert res["decision"] == "review"
    db.refresh(incoming)
    assert incoming.status == "open"               # never auto-suppressed
    assert incoming.parent_ticket_id is None


def test_fail_open_without_embeddings(db, customers, monkeypatch):
    a, _ = customers
    _candidate(db, a, _vec(0))
    incoming = _incoming(db, a)
    monkeypatch.setattr(dedup, "embed", lambda text: None)   # embeddings disabled/unavailable
    res = dedup.run_dedup(db, incoming.id)
    assert res["decision"] == "new"                # fail open — ticket stands
