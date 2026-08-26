"""Agent-driven approval workflows (atlas #680): the external agent drives via the API; Atlas is the
state machine + human-authority backstop.

Drives the workspace approvals API directly (the MCP tools are thin wrappers over these). The client
fixture is the workspace owner (a member), which stands in for the driving agent for these state-machine
tests; a separate test asserts the human-only final approval actually rejects an agent principal.
"""

import uuid

import pytest

from app.models.document import Document, DocumentRevision, SpecQuestion
from app.models.approval_workflow import ApprovalRun


def _approvals(slug):
    return f"/api/v1/workspaces/{slug}/approvals"


@pytest.fixture()
def ws_doc(db, support_ws, owner):
    doc = Document(workspace_id=support_ws.id, title="Policy draft", author_id=owner.id, readiness="draft")
    db.add(doc); db.flush()
    rev = DocumentRevision(document_id=doc.id, revision_number=1, editor_id=owner.id, title=doc.title,
                           content_json={"type": "doc", "content": []}, content_html="<p>b</p>",
                           content_text="the body")
    db.add(rev); db.flush()
    doc.current_revision_id = rev.id; db.flush()
    return doc


def _wf(client, slug, stages=2):
    r = client.post(f"{_approvals(slug)}/workflows", json={
        "name": "Approval", "driver": "agent",
        "stages": [{"name": f"Stage {i + 1}", "criteria": f"criteria {i + 1}"} for i in range(stages)]})
    assert r.status_code == 201, r.text
    assert r.json()["driver"] == "agent"
    return r.json()


def _start(client, slug, wf_id, doc_id):
    r = client.post(f"{_approvals(slug)}/workflows/{wf_id}/runs", json={"document_id": doc_id})
    assert r.status_code == 201, r.text
    return r.json()


# ── start parks (no auto-gate call) ───────────────────────────────────────────

def test_agent_workflow_start_parks_awaiting_agent(client, support_ws, ws_doc):
    wf = _wf(client, support_ws.slug)
    run = _start(client, support_ws.slug, wf["id"], str(ws_doc.id))
    assert run["status"] == "awaiting_agent" and run["current_position"] == 0
    assert run["current_stage"]["name"] == "Stage 1" and run["current_stage"]["criteria"] == "criteria 1"
    # the only timeline entry so far is the 'start' event — nothing auto-evaluated
    assert [r["action"] for r in run["results"]] == ["start"]


def test_awaiting_runs_discoverable_by_status(client, support_ws, ws_doc):
    wf = _wf(client, support_ws.slug)
    run = _start(client, support_ws.slug, wf["id"], str(ws_doc.id))
    rows = client.get(f"{_approvals(support_ws.slug)}/runs?status=awaiting_agent").json()
    assert any(r["id"] == run["id"] for r in rows)


# ── advance → final → human approval ──────────────────────────────────────────

def test_advance_to_final_then_human_approves_and_locks(client, support_ws, db, owner, ws_doc):
    wf = _wf(client, support_ws.slug, stages=2)
    run = _start(client, support_ws.slug, wf["id"], str(ws_doc.id))
    rid = run["id"]

    a1 = client.post(f"{_approvals(support_ws.slug)}/runs/{rid}/advance",
                     json={"rationale": "stage 1 met", "from_position": 0})
    assert a1.status_code == 200 and a1.json()["status"] == "awaiting_agent" and a1.json()["current_position"] == 1

    a2 = client.post(f"{_approvals(support_ws.slug)}/runs/{rid}/advance",
                     json={"rationale": "stage 2 met", "from_position": 1})
    assert a2.status_code == 200 and a2.json()["status"] == "awaiting_final_approval"

    # the agent did NOT approve — doc is not locked yet
    db.refresh(ws_doc)
    assert ws_doc.signoff_status != "approved" and ws_doc.is_locked is False

    # a human does the final approval → signoff + lock
    ap = client.post(f"{_approvals(support_ws.slug)}/runs/{rid}/approve")
    assert ap.status_code == 200 and ap.json()["status"] == "approved"
    db.refresh(ws_doc)
    assert ws_doc.signoff_status == "approved" and ws_doc.is_locked is True and str(ws_doc.locked_by_id) == str(owner.id)


def test_advance_requires_rationale(client, support_ws, ws_doc):
    wf = _wf(client, support_ws.slug)
    run = _start(client, support_ws.slug, wf["id"], str(ws_doc.id))
    r = client.post(f"{_approvals(support_ws.slug)}/runs/{run['id']}/advance", json={"rationale": "  "})
    assert r.status_code == 409 and "rationale" in r.text


def test_stale_position_rejected(client, support_ws, ws_doc):
    wf = _wf(client, support_ws.slug)
    run = _start(client, support_ws.slug, wf["id"], str(ws_doc.id))
    r = client.post(f"{_approvals(support_ws.slug)}/runs/{run['id']}/advance",
                    json={"rationale": "x", "from_position": 5})
    assert r.status_code == 409 and "stale" in r.text


def test_approve_before_final_is_conflict(client, support_ws, ws_doc):
    wf = _wf(client, support_ws.slug)
    run = _start(client, support_ws.slug, wf["id"], str(ws_doc.id))
    r = client.post(f"{_approvals(support_ws.slug)}/runs/{run['id']}/approve")
    assert r.status_code == 409 and "final approval" in r.text


# ── ask → answer (with Slack attribution) → re-decide ─────────────────────────

def test_ask_blocks_then_answer_returns_to_agent(client, support_ws, db, ws_doc):
    wf = _wf(client, support_ws.slug)
    run = _start(client, support_ws.slug, wf["id"], str(ws_doc.id))
    rid = run["id"]

    asked = client.post(f"{_approvals(support_ws.slug)}/runs/{rid}/ask",
                        json={"question": "Is the retention clause required here?"})
    assert asked.status_code == 200 and asked.json()["status"] == "blocked"
    assert asked.json()["open_questions"], asked.text
    qid = asked.json()["open_questions"][0]["id"]

    # a needs_decision question landed on the doc
    sq = db.query(SpecQuestion).filter(SpecQuestion.id == qid).first()
    assert sq.classification == "needs_decision"

    # the agent relays the Slack answer + who said it
    ans = client.post(f"{_approvals(support_ws.slug)}/runs/{rid}/answer", json={
        "question_id": qid, "answer": "Yes, keep it.",
        "answered_by_label": "Jane – Legal",
        "answered_by_external": {"source": "slack", "id": "U123", "label": "Jane – Legal"}})
    assert ans.status_code == 200 and ans.json()["status"] == "awaiting_agent"

    db.refresh(sq)
    assert sq.status == "answered" and sq.answer == "Yes, keep it."
    assert sq.answered_by_external == {"source": "slack", "id": "U123", "label": "Jane – Legal"}


# ── reject → doc back to needs_rework ─────────────────────────────────────────

def test_journey_is_complete_and_attributed(client, support_ws, db, owner, ws_doc):
    """The full journey: start → ask → answer(attributed) → advance → final human approval — each
    step recorded with an actor + timestamp (atlas #682)."""
    wf = _wf(client, support_ws.slug, stages=1)
    run = _start(client, support_ws.slug, wf["id"], str(ws_doc.id))
    rid = run["id"]
    asked = client.post(f"{_approvals(support_ws.slug)}/runs/{rid}/ask",
                        json={"question": "Retention clause needed?"}).json()
    qid = asked["open_questions"][0]["id"]
    client.post(f"{_approvals(support_ws.slug)}/runs/{rid}/answer", json={
        "question_id": qid, "answer": "Yes",
        "answered_by_external": {"source": "slack", "id": "U9", "label": "Jane – Legal"}})
    client.post(f"{_approvals(support_ws.slug)}/runs/{rid}/advance",
                json={"rationale": "clause added", "from_position": 0})
    final = client.post(f"{_approvals(support_ws.slug)}/runs/{rid}/approve").json()

    actions = [r["action"] for r in final["results"]]
    assert actions == ["start", "ask", "answer", "advance", "approve"]
    by_action = {r["action"]: r for r in final["results"]}
    assert by_action["start"]["actor"] == owner.username        # who started
    assert by_action["answer"]["actor"] == "Jane – Legal"        # Slack answerer attribution
    assert by_action["approve"]["actor"] == owner.username       # human final approval
    assert all(r["created_at"] for r in final["results"])        # every step timestamped


def test_reject_sends_document_to_needs_rework(client, support_ws, db, ws_doc):
    wf = _wf(client, support_ws.slug)
    run = _start(client, support_ws.slug, wf["id"], str(ws_doc.id))
    r = client.post(f"{_approvals(support_ws.slug)}/runs/{run['id']}/reject",
                    json={"reason": "missing mandatory sections"})
    assert r.status_code == 200 and r.json()["status"] == "needs_rework"
    db.refresh(ws_doc)
    assert ws_doc.readiness == "needs_rework"


# ── human-only final approval ─────────────────────────────────────────────────

def test_agent_principal_cannot_final_approve(client, support_ws, db, ws_doc, make_user):
    wf = _wf(client, support_ws.slug, stages=1)
    run = _start(client, support_ws.slug, wf["id"], str(ws_doc.id))
    rid = run["id"]
    client.post(f"{_approvals(support_ws.slug)}/runs/{rid}/advance",
                json={"rationale": "ok", "from_position": 0})
    # an agent principal is refused the final approval (blocked by the human-only + member guards)
    agent = make_user(user_type="agent")
    client.set_user(agent)
    r = client.post(f"{_approvals(support_ws.slug)}/runs/{rid}/approve")
    assert r.status_code == 403
    # the run stayed at awaiting_final_approval — the agent did not cross the line
    db.refresh(ws_doc)
    assert ws_doc.signoff_status != "approved"
