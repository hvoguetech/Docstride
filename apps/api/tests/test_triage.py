"""Triage pipeline — Understand (mocked LLM) + deterministic impact matrix + routing."""

import json

import pytest

from app.core.config import settings
from app.models.support import SupportCustomer, SupportTicket
from app.models.ticket_analysis import TicketAnalysis
from app.services import triage
from app.services import known_issue_agent


@pytest.fixture(autouse=True)
def _triage_env(monkeypatch):
    """Exercise the deterministic pipeline + fallback, not the agent. A platform OPENAI key
    makes the 'triage' stage resolvable (transition fallback), and the known-issue agent is
    disabled to avoid real calls."""
    monkeypatch.setattr(known_issue_agent, "is_enabled", lambda: False)
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "test-openai", raising=False)


# --- pure functions ---

@pytest.mark.parametrize("cat,sev,blast,tier,expected", [
    ("bug", "critical", "widespread", "enterprise", "P0"),
    ("outage", "low", "single", "standard", "P1"),    # outage floor
    ("bug", "high", "single", "business", "P1"),   # high*2(6)+business(1) = 7 → P1
    ("question", "low", "single", "free", "P3"),
    ("bug", "medium", "unknown", None, "P2"),          # None tier → standard
])
def test_impact_matrix(cat, sev, blast, tier, expected):
    assert triage.impact_priority(cat, sev, blast, tier) == expected


@pytest.mark.parametrize("cat,prio,conf,dest", [
    ("bug", "P0", 0.9, "engineering"),
    ("bug", "P1", 0.9, "engineering"),
    ("bug", "P2", 0.9, "support_engineer"),
    ("feature", "P2", 0.9, "product"),
    ("billing", "P2", 0.9, "customer_success"),
    ("config", "P3", 0.9, "support_engineer"),
    ("feature", "P1", 0.3, "human_triage"),            # low confidence overrides
])
def test_routing_policy(cat, prio, conf, dest):
    assert triage.route(cat, prio, False, conf)[0] == dest


# --- pipeline ---

_LLM = json.dumps({
    "intent_summary": "CSV export fails for large reports",
    "category": "bug", "severity": "high", "affected_functionality": "CSV export",
    "blast_radius": "multiple", "sentiment": "frustrated",
    "entities": {"product": "reports"}, "confidence": 0.9,
})


@pytest.fixture()
def ticket(db, support_ws):
    cust = SupportCustomer(name="Acme", workspace_id=support_ws.id, tier="enterprise")
    db.add(cust)
    db.flush()
    t = SupportTicket(customer_id=cust.id, channel="slack", source_message_id="tri-1",
                      subject="export broken", body_normalized="the CSV export times out", status="open")
    db.add(t)
    db.flush()
    return t


def test_run_triage_persists_analysis(db, ticket, monkeypatch):
    monkeypatch.setattr(triage, "complete", lambda s, u, **k: _LLM)
    res = triage.run_triage(db, ticket.id)
    assert res["category"] == "bug"
    a = db.query(TicketAnalysis).filter(TicketAnalysis.ticket_id == ticket.id).first()
    assert a is not None
    assert a.category == "bug" and a.severity == "high" and a.blast_radius == "multiple"
    assert a.customer_tier == "enterprise"
    assert a.priority == "P1"                      # high*2(6) + enterprise(2) + multiple(1) = 9 → P1
    assert a.routing_destination == "engineering"  # bug @ P1
    assert a.intent_summary.startswith("CSV export fails")


def test_run_triage_fail_open_without_llm(db, ticket, monkeypatch):
    monkeypatch.setattr(triage, "complete", lambda s, u, **k: None)   # LLM disabled
    triage.run_triage(db, ticket.id)
    a = db.query(TicketAnalysis).filter(TicketAnalysis.ticket_id == ticket.id).first()
    assert a.category == "other"
    assert a.routing_destination == "human_triage"   # low confidence → human


def test_run_triage_reuses_dedup_known_issue(db, support_ws, ticket, monkeypatch):
    other = SupportTicket(customer_id=ticket.customer_id, channel="slack",
                          source_message_id="known-1", body_normalized="same problem", status="open")
    db.add(other)
    db.flush()
    ticket.dedup_matched_ticket_id = other.id
    db.flush()
    monkeypatch.setattr(triage, "complete", lambda s, u, **k: _LLM)
    triage.run_triage(db, ticket.id)
    a = db.query(TicketAnalysis).filter(TicketAnalysis.ticket_id == ticket.id).first()
    assert str(a.known_issue_ticket_id) == str(other.id)


def test_analysis_endpoint(client, db, support_ws, ticket, monkeypatch):
    monkeypatch.setattr(triage, "complete", lambda s, u, **k: _LLM)
    triage.run_triage(db, ticket.id)
    resp = client.get(f"/api/v1/workspaces/{support_ws.slug}/support/tickets/{ticket.id}/analysis")
    assert resp.status_code == 200, resp.text
    assert resp.json()["priority"] == "P1"
    assert resp.json()["routing_destination"] == "engineering"


def test_ticket_list_embeds_triage_summary(client, db, support_ws, ticket, monkeypatch):
    monkeypatch.setattr(triage, "complete", lambda s, u, **k: _LLM)
    triage.run_triage(db, ticket.id)
    resp = client.get(f"/api/v1/workspaces/{support_ws.slug}/support/tickets?customer_id={ticket.customer_id}")
    assert resp.status_code == 200, resp.text
    row = next(t for t in resp.json() if t["id"] == str(ticket.id))
    assert row["triage"]["priority"] == "P1"
    assert row["triage"]["category"] == "bug"
    assert row["triage"]["routing_destination"] == "engineering"
    assert row["triage"]["has_known_issue"] is False
