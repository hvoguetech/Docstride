"""Custom document-approval workflows (atlas #679): staged LLM gates → advance or ask.

The gate CALL (command_dispatch.run_command) is stubbed to script pass/fail verdicts, so no live LLM
or webhook is hit — these exercise the orchestrator: advance on pass, drive real approval on the final
pass, block + post-a-question-to-the-responsible-person on fail, and retry after resolution.
"""

import uuid

import pytest

from app.models.document import Document, DocumentRevision, SpecQuestion
from app.models.mention import Mention
from app.models.command import Command
from app.models.approval_workflow import ApprovalRun
from app.services import approval_engine


def _approvals(slug):
    return f"/api/v1/workspaces/{slug}/approvals"


@pytest.fixture()
def ws_doc(db, support_ws, owner):
    """A workspace-scoped (repo-less) document in support_ws."""
    doc = Document(workspace_id=support_ws.id, title="Policy draft", author_id=owner.id, readiness="draft")
    db.add(doc); db.flush()
    rev = DocumentRevision(document_id=doc.id, revision_number=1, editor_id=owner.id,
                           title=doc.title, content_json={"type": "doc", "content": []},
                           content_html="<p>body</p>", content_text="the document body")
    db.add(rev); db.flush()
    doc.current_revision_id = rev.id; db.flush()
    return doc


def _make_gate_command(db, support_ws, owner, slug):
    """A prompt command to act as a gate (the actual call is stubbed in these tests)."""
    cmd = Command(workspace_id=support_ws.id, slug=slug, title=slug, action_type="prompt",
                  prompt_template="decide", delivery_mode="pull", created_by_id=owner.id)
    db.add(cmd); db.flush()
    return cmd


def _script(monkeypatch, verdicts):
    """Stub the engine's gate call to return the next scripted verdict per invocation."""
    seq = list(verdicts)

    def _fake_run(db, cmd, payload, actor_id=None):
        v = seq.pop(0) if seq else {"verdict": "pass", "response": "ok"}
        return {"result": _as_json(v), "invocation_id": str(uuid.uuid4())}

    monkeypatch.setattr(approval_engine.command_dispatch, "run_command", _fake_run)


def _as_json(v):
    import json
    return json.dumps(v)


def _create_workflow(client, slug, stages):
    # These tests exercise the legacy GATE-driven mode (Atlas calls a gate command per stage); the
    # default driver is now 'agent' (#680), so declare 'gates' explicitly.
    r = client.post(f"{_approvals(slug)}/workflows", json={
        "name": "Approval", "driver": "gates", "stages": stages})
    assert r.status_code == 201, r.text
    return r.json()


# ── definition ────────────────────────────────────────────────────────────────

def test_create_and_get_workflow(client, support_ws, db, owner):
    _make_gate_command(db, support_ws, owner, "gate-a")
    wf = _create_workflow(client, support_ws.slug, [
        {"name": "Legal", "gate_command_slug": "gate-a", "responsible_username": owner.username}])
    assert wf["stages"][0]["gate_command_slug"] == "gate-a"
    assert wf["stages"][0]["responsible_username"] == owner.username
    got = client.get(f"{_approvals(support_ws.slug)}/workflows/{wf['id']}")
    assert got.status_code == 200 and got.json()["name"] == "Approval"


def test_create_workflow_requires_owner(client, support_ws, make_user, db, owner):
    _make_gate_command(db, support_ws, owner, "g")
    client.set_user(make_user(user_type="human"))
    r = client.post(f"{_approvals(support_ws.slug)}/workflows", json={"name": "X", "stages": []})
    assert r.status_code == 403


def test_unknown_gate_command_422(client, support_ws):
    r = client.post(f"{_approvals(support_ws.slug)}/workflows", json={
        "name": "X", "stages": [{"name": "S", "gate_command_slug": "nope"}]})
    assert r.status_code == 422 and "not found" in r.text


# ── run: all pass → real approval ─────────────────────────────────────────────

def test_all_pass_approves_and_locks_document(client, support_ws, db, owner, ws_doc, monkeypatch):
    _make_gate_command(db, support_ws, owner, "g1")
    _make_gate_command(db, support_ws, owner, "g2")
    wf = _create_workflow(client, support_ws.slug, [
        {"name": "Stage 1", "gate_command_slug": "g1", "responsible_username": owner.username},
        {"name": "Stage 2", "gate_command_slug": "g2", "responsible_username": owner.username}])
    _script(monkeypatch, [{"verdict": "pass", "response": "ok1"}, {"verdict": "pass", "response": "ok2"}])

    r = client.post(f"{_approvals(support_ws.slug)}/workflows/{wf['id']}/runs",
                    json={"document_id": str(ws_doc.id)})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "approved" and body["current_position"] == 2
    assert [x["verdict"] for x in body["results"] if x["verdict"]] == ["pass", "pass"]

    db.refresh(ws_doc)
    assert ws_doc.signoff_status == "approved" and ws_doc.is_locked is True
    assert str(ws_doc.locked_by_id) == str(owner.id)   # anchored to the human who started the run


# ── run: fail → block + ask the responsible person ────────────────────────────

def test_fail_blocks_and_posts_question_to_responsible(client, support_ws, db, owner, ws_doc,
                                                       make_user, monkeypatch):
    reviewer = make_user(user_type="human")
    _make_gate_command(db, support_ws, owner, "g1")
    wf = _create_workflow(client, support_ws.slug, [
        {"name": "Legal review", "gate_command_slug": "g1", "responsible_username": reviewer.username}])
    _script(monkeypatch, [{"verdict": "fail", "response": "missing a data-retention clause",
                           "question": "Please add a data-retention clause."}])

    r = client.post(f"{_approvals(support_ws.slug)}/workflows/{wf['id']}/runs",
                    json={"document_id": str(ws_doc.id)})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "blocked" and body["current_position"] == 0
    fail = next(r for r in body["results"] if r["verdict"] == "fail")
    assert fail["question_id"]

    # a needs_decision question landed on the doc …
    sq = db.query(SpecQuestion).filter(SpecQuestion.document_id == ws_doc.id).first()
    assert sq is not None and sq.classification == "needs_decision" and "data-retention" in sq.question
    # … and it was routed to the responsible reviewer's inbox
    men = db.query(Mention).filter(Mention.source_type == "approval_gate",
                                   Mention.source_id == ws_doc.id,
                                   Mention.mentioned_user_id == reviewer.id).first()
    assert men is not None
    # the document is NOT approved
    db.refresh(ws_doc)
    assert ws_doc.signoff_status != "approved" and ws_doc.is_locked is False


def test_retry_after_resolution_advances(client, support_ws, db, owner, ws_doc, monkeypatch):
    _make_gate_command(db, support_ws, owner, "g1")
    wf = _create_workflow(client, support_ws.slug, [
        {"name": "S1", "gate_command_slug": "g1", "responsible_username": owner.username}])
    # first the gate fails, then (after the human fixes the doc) it passes on retry
    _script(monkeypatch, [{"verdict": "fail", "response": "no"}, {"verdict": "pass", "response": "yes"}])

    run = client.post(f"{_approvals(support_ws.slug)}/workflows/{wf['id']}/runs",
                      json={"document_id": str(ws_doc.id)}).json()
    assert run["status"] == "blocked"

    r = client.post(f"{_approvals(support_ws.slug)}/runs/{run['id']}/retry")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "approved"
    db.refresh(ws_doc)
    assert ws_doc.signoff_status == "approved"


def test_gate_with_no_command_errors_and_blocks(client, support_ws, db, owner, ws_doc, monkeypatch):
    # a stage whose gate command is missing → engine records an error verdict + blocks (never advances)
    wf = _create_workflow(client, support_ws.slug, [
        {"name": "S1", "gate_command_slug": None, "responsible_username": owner.username}])
    r = client.post(f"{_approvals(support_ws.slug)}/workflows/{wf['id']}/runs",
                    json={"document_id": str(ws_doc.id)})
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "blocked"
    assert any(x["verdict"] == "error" for x in r.json()["results"])


def test_start_run_requires_stages(client, support_ws):
    wf = _create_workflow(client, support_ws.slug, [])
    r = client.post(f"{_approvals(support_ws.slug)}/workflows/{wf['id']}/runs",
                    json={"document_id": str(uuid.uuid4())})
    assert r.status_code == 422 and "no stages" in r.text


def test_run_lists_by_document(client, support_ws, db, owner, ws_doc, monkeypatch):
    _make_gate_command(db, support_ws, owner, "g1")
    wf = _create_workflow(client, support_ws.slug, [
        {"name": "S1", "gate_command_slug": "g1", "responsible_username": owner.username}])
    _script(monkeypatch, [{"verdict": "pass"}])
    client.post(f"{_approvals(support_ws.slug)}/workflows/{wf['id']}/runs",
                json={"document_id": str(ws_doc.id)})
    rows = client.get(f"{_approvals(support_ws.slug)}/runs?document_id={ws_doc.id}").json()
    assert len(rows) == 1 and rows[0]["document_id"] == str(ws_doc.id)
