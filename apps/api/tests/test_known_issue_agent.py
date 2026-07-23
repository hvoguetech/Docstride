"""Known-Issue agent — autonomous tool loop (LiteLLM seam mocked)."""

import json

import pytest

from app.core.config import settings
from app.models.support import SupportCustomer, SupportTicket
from app.services import known_issue_agent as kia


@pytest.fixture()
def ticket(db, support_ws):
    c = SupportCustomer(name="Acme", workspace_id=support_ws.id)
    db.add(c)
    db.flush()
    t = SupportTicket(customer_id=c.id, channel="slack", source_message_id="kia-1",
                      subject="export broken", body_normalized="csv export times out", status="open")
    other = SupportTicket(customer_id=c.id, channel="slack", source_message_id="kia-known",
                          subject="csv export", body_normalized="export fails", status="open")
    db.add_all([t, other])
    db.flush()
    return t, other


def test_disabled_without_key(monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", None)
    assert kia.is_enabled() is False


def test_agent_loop_calls_tool_then_answers(db, ticket, monkeypatch):
    t, other = ticket
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "x")
    monkeypatch.setattr(kia, "embed", lambda q: None)  # keep _search_tickets offline
    script = [
        {"content": None, "tool_calls": [{"id": "c1", "name": "search_similar_tickets",
                                          "args": {"query": "csv export"}}]},
        {"content": json.dumps({"matched_ticket_id": str(other.id), "confidence": 0.9,
                                "summary": "same export bug"}), "tool_calls": []},
    ]
    turns = []
    def fake_chat(messages, tools, **k):
        turns.append(messages)
        return script.pop(0)
    monkeypatch.setattr(kia, "_chat", fake_chat)

    verdict = kia.investigate(db, t)
    assert verdict["matched_ticket_id"] == str(other.id)
    assert verdict["confidence"] == 0.9
    assert len(turns) == 2          # one tool-call turn, one final-answer turn


def test_agent_search_tool_uses_pgvector(db, ticket, monkeypatch):
    """When embed returns a vector, the search tool runs a real pgvector query."""
    from app.models.support import EMBEDDING_DIM
    t, other = ticket
    other.embedding = [1.0] + [0.0] * (EMBEDDING_DIM - 1)
    db.flush()
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "x")
    monkeypatch.setattr(kia, "embed", lambda q: [1.0] + [0.0] * (EMBEDDING_DIM - 1))
    results = kia._search_tickets(db, t, "export")
    assert any(r["ticket_id"] == str(other.id) for r in results)


def test_triage_uses_agent_verdict(db, ticket, monkeypatch):
    from app.services import triage
    from app.models.ticket_analysis import TicketAnalysis
    t, other = ticket
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "x")
    monkeypatch.setattr(triage, "complete", lambda s, u, **k: json.dumps(
        {"category": "bug", "severity": "high", "blast_radius": "single",
         "confidence": 0.9, "intent_summary": "x"}))
    monkeypatch.setattr(kia, "is_enabled", lambda: True)
    monkeypatch.setattr(kia, "investigate",
                        lambda db_, tk: {"matched_ticket_id": str(other.id), "confidence": 0.88,
                                         "summary": "known", "kb_citations": [{"doc": "rn-1"}]})
    triage.run_triage(db, t.id)
    a = db.query(TicketAnalysis).filter(TicketAnalysis.ticket_id == t.id).first()
    assert str(a.known_issue_ticket_id) == str(other.id)
    assert a.known_issue_confidence == 0.88
