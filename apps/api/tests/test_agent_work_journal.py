"""Agent work journal (docs/agent-work-journal-plan.md): plan, progress, feedback + questions,
bulk subtasks, noise control and progress sinks.

DB-backed; skips when the dev Postgres is unreachable (conftest)."""
from __future__ import annotations

import json

import httpx
import pytest

from app.models.issue import Comment


def _base(repo):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/issues"


def _claim(db, issue, user):
    issue.is_locked, issue.locked_by_id, issue.status = True, user.id, "in_progress"
    db.flush()


# ── A. plan ────────────────────────────────────────────────────────────────────

def test_set_plan_and_rollup(client, repo, make_issue):
    issue = make_issue()
    r = client.put(f"{_base(repo)}/{issue.number}/plan", json={"steps": [{"title": f"Step {i}"} for i in range(5)]})
    assert r.status_code == 200, r.text
    assert r.json()["version"] == 1 and r.json()["rollup"]["total"] == 5 and r.json()["rollup"]["done"] == 0


def test_replan_keeps_matching_steps(client, repo, make_issue):
    issue = make_issue()
    first = client.put(f"{_base(repo)}/{issue.number}/plan",
                       json={"steps": [{"title": "Design"}, {"title": "Build"}, {"title": "Test"}, {"title": "Ship"}]}).json()
    ids = {s["title"]: s["id"] for s in first["steps"]}
    client.patch(f"{_base(repo)}/{issue.number}/plan/steps/1", json={"status": "done"})
    second = client.put(f"{_base(repo)}/{issue.number}/plan",
                        json={"steps": [{"title": "design"}, {"title": "Build"}, {"title": "Test"}, {"title": "Docs"}]}).json()
    by = {s["title"]: s for s in second["steps"]}
    assert by["design"]["id"] == ids["Design"] and by["design"]["status"] == "done"
    assert by["Build"]["id"] == ids["Build"] and second["version"] == 2 and "Ship" not in by


def test_update_step_moves_rollup(client, repo, make_issue):
    issue = make_issue()
    client.put(f"{_base(repo)}/{issue.number}/plan", json={"steps": [{"title": "A"}, {"title": "B"}]})
    r = client.patch(f"{_base(repo)}/{issue.number}/plan/steps/A", json={"status": "done"})
    assert r.status_code == 200 and r.json()["rollup"]["done"] == 1


def test_agent_needs_claim_and_version_conflict(client, db, repo, make_issue, agent_user):
    issue = make_issue()
    client.set_user(agent_user)
    assert client.put(f"{_base(repo)}/{issue.number}/plan", json={"steps": [{"title": "x"}]}).status_code == 403
    _claim(db, issue, agent_user)
    assert client.put(f"{_base(repo)}/{issue.number}/plan", json={"steps": [{"title": "x"}]}).status_code == 200
    stale = client.put(f"{_base(repo)}/{issue.number}/plan", json={"steps": [{"title": "y"}], "expected_version": 0})
    assert stale.status_code == 409


# ── B. progress ────────────────────────────────────────────────────────────────

def test_progress_marks_step_doing_and_is_idempotent(client, db, repo, make_issue):
    issue = make_issue()
    client.put(f"{_base(repo)}/{issue.number}/plan", json={"steps": [{"title": "Migrate"}, {"title": "Wire UI"}]})
    body = {"summary": "Writing the migration", "step": "1", "client_key": "p-1"}
    a = client.post(f"{_base(repo)}/{issue.number}/progress", json=body)
    b = client.post(f"{_base(repo)}/{issue.number}/progress", json=body)
    assert a.status_code == 201 and a.json()["id"] == b.json()["id"]
    plan = client.get(f"{_base(repo)}/{issue.number}/plan").json()
    assert plan["steps"][0]["status"] == "doing"
    assert db.query(Comment).filter(Comment.issue_id == issue.id, Comment.kind == "progress").count() == 1


def test_progress_does_not_fire_comment_automations(client, repo, make_issue, monkeypatch):
    from app.services import event_bus as eb
    seen = []
    async def _emit(event, data):
        seen.append(event)
    monkeypatch.setattr(eb.event_bus, "emit", _emit)
    issue = make_issue()
    client.post(f"{_base(repo)}/{issue.number}/progress", json={"summary": "tick"})
    assert "comment_added" not in seen


def test_issue_shows_agent_activity(client, repo, make_issue):
    issue = make_issue()
    client.put(f"{_base(repo)}/{issue.number}/plan", json={"steps": [{"title": "A"}, {"title": "B"}, {"title": "C"}]})
    client.post(f"{_base(repo)}/{issue.number}/progress", json={"summary": "on B", "step": "2"})
    j = client.get(f"{_base(repo)}/{issue.number}").json()
    act = j["agent_activity"]
    assert act["summary"] == "on B" and act["step"]["position"] == 2 and act["step"]["total"] == 3
    assert j["plan"]["rollup"]["total"] == 3


# ── C. feedback + questions ─────────────────────────────────────────────────────

def test_feedback_returns_new_comments_once(client, db, repo, make_issue, agent_user, owner):
    issue = make_issue()
    client.set_user(agent_user)
    assert client.get(f"{_base(repo)}/{issue.number}/feedback").json()["items"] == []
    db.add(Comment(issue_id=issue.id, author_id=owner.id, body="Please use the v2 API", kind="comment"))
    db.add(Comment(issue_id=issue.id, author_id=agent_user.id, body="my own note", kind="comment"))
    db.add(Comment(issue_id=issue.id, author_id=owner.id, body="progress by someone", kind="progress"))
    db.flush()
    peek = client.get(f"{_base(repo)}/{issue.number}/feedback", params={"peek": "true"}).json()["items"]
    assert [i["body"] for i in peek] == ["Please use the v2 API"]
    first = client.get(f"{_base(repo)}/{issue.number}/feedback").json()["items"]
    assert [i["body"] for i in first] == ["Please use the v2 API"]
    assert client.get(f"{_base(repo)}/{issue.number}/feedback").json()["items"] == []


def test_question_waits_notifies_and_answer_reaches_agent(client, db, repo, make_issue, agent_user, owner):
    from app.models.mention import Mention
    issue = make_issue()
    _claim(db, issue, agent_user)
    client.set_user(agent_user)
    client.get(f"{_base(repo)}/{issue.number}/feedback")          # start the agent's cursor
    q = client.post(f"{_base(repo)}/{issue.number}/questions",
                    json={"question": "Postgres or SQLite for tests?", "options": ["Postgres", "SQLite"]})
    assert q.status_code == 201, q.text
    assert q.json()["status"] == "waiting" and q.json()["notified"] == owner.username
    qid = q.json()["question"]["id"]
    assert db.query(Mention).filter(Mention.source_id == qid, Mention.mentioned_user_id == owner.id).count() == 1

    # an agent can't answer
    assert client.post(f"{_base(repo)}/{issue.number}/questions/{qid}/answer", json={"choice": "SQLite"}).status_code == 403

    client.set_user(owner)
    a = client.post(f"{_base(repo)}/{issue.number}/questions/{qid}/answer", json={"choice": "Postgres"})
    assert a.status_code == 201 and a.json()["status"] == "in_progress"

    client.set_user(agent_user)
    items = client.get(f"{_base(repo)}/{issue.number}/feedback").json()["items"]
    assert any(i["kind"] == "answer" and i["meta"]["choice"] == "Postgres" for i in items)


def test_mark_feedback_addressed(client, db, repo, make_issue, agent_user, owner):
    issue = make_issue()
    c = Comment(issue_id=issue.id, author_id=owner.id, body="rename the flag", kind="comment")
    db.add(c); db.flush()
    client.set_user(agent_user)
    r = client.post(f"{_base(repo)}/{issue.number}/feedback/{c.id}/addressed", json={"note": "Renamed."})
    assert r.status_code == 200 and r.json()["addressed_by"]["username"] == agent_user.username
    comments = client.get(f"{_base(repo)}/{issue.number}/comments").json()
    hit = next(x for x in comments if x["id"] == str(c.id))
    assert hit["addressed_at"] is not None


def test_waiting_issue_leaves_ready_queue(client, db, repo, make_issue):
    issue = make_issue()
    issue.status = "waiting"; db.flush()
    tasks = client.get(f"/api/v1/repos/{repo.owner.username}/{repo.name}/tasks/queue").json()["tasks"]
    assert issue.number not in {t["issue_number"] for t in tasks}


# ── D. subtasks ─────────────────────────────────────────────────────────────────

def test_subtasks_inherit_and_are_idempotent(client, db, repo, make_issue, make_spec_doc, link_issue_doc):
    from app.models.issue import Label
    parent = make_issue()
    doc = make_spec_doc()
    link_issue_doc(parent, doc)
    lab = Label(repository_id=repo.id, name="backend", color="#000000")
    db.add(lab); db.flush()
    parent.labels.append(lab); db.flush()
    items = [{"title": f"Part {i}", "key": f"k{i}"} for i in range(5)]
    r = client.post(f"{_base(repo)}/{parent.number}/subtasks", json={"items": items})
    assert r.status_code == 201, r.text
    created = r.json()["created"]
    assert len(created) == 5 and r.json()["subtasks"]["total"] == 5
    child = client.get(f"{_base(repo)}/{created[0]['issue_number']}").json()
    assert [l["name"] for l in child["labels"]] == ["backend"]
    again = client.post(f"{_base(repo)}/{parent.number}/subtasks", json={"items": items}).json()
    assert again["created"] == [] and len(again["existing"]) == 5


def test_subtask_title_duplicate_and_rollup(client, db, repo, make_issue):
    from app.models.issue import IssueState
    parent = make_issue()
    out = client.post(f"{_base(repo)}/{parent.number}/subtasks", json={"items": [{"title": "Write tests"}, {"title": "Docs"}]}).json()
    dup = client.post(f"{_base(repo)}/{parent.number}/subtasks", json={"items": [{"title": "  write   TESTS "}]}).json()
    assert dup["created"] == [] and dup["existing"][0]["issue_number"] == out["created"][0]["issue_number"]
    from app.models.issue import Issue
    kid = db.query(Issue).filter(Issue.repository_id == repo.id, Issue.number == out["created"][1]["issue_number"]).first()
    kid.status = "dev_done"; db.flush()
    assert client.get(f"{_base(repo)}/{parent.number}").json()["subtasks"] == {"total": 2, "done": 1, "open": 1}


def test_too_many_subtasks(client, repo, make_issue):
    parent = make_issue()
    r = client.post(f"{_base(repo)}/{parent.number}/subtasks", json={"items": [{"title": f"t{i}"} for i in range(51)]})
    assert r.status_code == 422


def test_create_task_key_is_idempotent(client, repo):
    url = f"/api/v1/repos/{repo.owner.username}/{repo.name}/tasks/create"
    a = client.post(url, json={"title": "Fix flaky test", "creation_key": "flaky-1"}).json()
    b = client.post(url, json={"title": "Fix flaky test", "creation_key": "flaky-1"}).json()
    assert a["issue_number"] == b["issue_number"] and b.get("existing") is True


# ── E. noise ────────────────────────────────────────────────────────────────────

def test_one_slack_message_per_subtask_batch(client, repo, make_issue, monkeypatch):
    from app.services import notifications
    sent = []
    async def _slack(url, message, channel=None):
        sent.append(message)
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hooks.example/x")
    monkeypatch.setattr(notifications, "send_slack_notification", _slack)
    parent = make_issue()
    r = client.post(f"{_base(repo)}/{parent.number}/subtasks", json={"items": [{"title": f"s{i}"} for i in range(8)]})
    assert r.status_code == 201
    assert len(sent) == 1 and "8 subtasks" in sent[0]


def test_progress_and_plan_send_no_notifications(client, repo, make_issue, monkeypatch):
    from app.services import notifications
    sent = []
    async def _slack(url, message, channel=None):
        sent.append(message)
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hooks.example/x")
    monkeypatch.setattr(notifications, "send_slack_notification", _slack)
    issue = make_issue()
    client.put(f"{_base(repo)}/{issue.number}/plan", json={"steps": [{"title": "a"}]})
    client.post(f"{_base(repo)}/{issue.number}/progress", json={"summary": "tick"})
    assert sent == []


# ── F. progress sinks ───────────────────────────────────────────────────────────

@pytest.fixture
def ws_repo(db, repo, support_ws):
    repo.workspace_id = support_ws.id
    db.flush()
    return repo


def _sinks(ws):
    return f"/api/v1/workspaces/{ws.slug}/progress-sinks"


def test_no_sink_sends_nothing(client, ws_repo, make_issue, monkeypatch):
    from app.services import progress_sinks
    queued = []
    monkeypatch.setattr(progress_sinks, "_enqueue", lambda sid, p: queued.append(p))
    issue = make_issue()
    client.post(f"{_base(ws_repo)}/{issue.number}/progress", json={"summary": "x"})
    assert queued == []


def test_subscribed_sink_gets_progress_only(client, db, ws_repo, support_ws, make_issue, monkeypatch):
    from app.services import progress_sinks
    queued = []
    monkeypatch.setattr(progress_sinks, "_enqueue", lambda sid, p: queued.append(p))
    r = client.post(_sinks(support_ws), json={"name": "Tracker", "endpoint_url": "https://tracker.example/mcp",
                                              "auth": {"type": "bearer", "token": "s3cret"}, "events": ["progress"]})
    assert r.status_code == 201, r.text
    assert "s3cret" not in r.text                                  # secrets never returned
    issue = make_issue()
    client.put(f"{_base(ws_repo)}/{issue.number}/plan", json={"steps": [{"title": "a"}]})   # not subscribed
    client.post(f"{_base(ws_repo)}/{issue.number}/progress", json={"summary": "halfway", "step": "1"})
    assert [p["event"] for p in queued] == ["progress"]
    assert queued[0]["summary"] == "halfway" and queued[0]["issue"]["number"] == issue.number


def _mcp_transport(calls, *, fail=False):
    def handler(request: httpx.Request):
        msg = json.loads(request.content)
        calls.append((msg.get("method"), msg.get("params"), dict(request.headers)))
        if msg.get("method") == "initialize":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": {"capabilities": {}}},
                                  headers={"mcp-session-id": "sess-1"})
        if msg.get("method") == "tools/call":
            if fail:
                return httpx.Response(200, json={"jsonrpc": "2.0", "id": 2,
                                                 "result": {"isError": True, "content": [{"type": "text", "text": "no such project"}]}})
            sse = "event: message\ndata: " + json.dumps({"jsonrpc": "2.0", "id": 2, "result": {"content": []}}) + "\n\n"
            return httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"})
        return httpx.Response(202)
    return httpx.MockTransport(handler)


def test_mcp_delivery_remaps_and_records(db, support_ws):
    from app.models.progress_sink import ProgressSink
    from app.core.crypto import encrypt_secret
    from app.services import progress_sinks
    sink = ProgressSink(workspace_id=support_ws.id, name="T", kind="mcp", endpoint_url="https://t.example/mcp",
                        auth_encrypted=encrypt_secret(json.dumps({"type": "bearer", "token": "tok"})),
                        events=["progress"], tool_name="log_update", arg_map={"summary": "note"})
    db.add(sink); db.flush()
    calls = []
    with httpx.Client(transport=_mcp_transport(calls)) as c:
        progress_sinks.deliver(db, sink, {"id": "e1", "event": "progress", "summary": "did X"}, client=c)
    tool = next(p for m, p, h in calls if m == "tools/call")
    assert tool["name"] == "log_update" and tool["arguments"]["note"] == "did X" and "summary" not in tool["arguments"]
    assert all(h.get("authorization") == "Bearer tok" for m, p, h in calls)
    assert any(h.get("mcp-session-id") == "sess-1" for m, p, h in calls if m == "tools/call")
    assert sink.last_error is None and sink.last_delivery_at is not None


def test_failed_delivery_records_error(db, support_ws):
    from app.models.progress_sink import ProgressSink
    from app.services import progress_sinks
    sink = ProgressSink(workspace_id=support_ws.id, name="T", kind="mcp", endpoint_url="https://t.example/mcp",
                        events=["progress"], tool_name="record_progress")
    db.add(sink); db.flush()
    with httpx.Client(transport=_mcp_transport([], fail=True)) as c:
        with pytest.raises(progress_sinks.SinkError):
            progress_sinks.deliver(db, sink, {"id": "e1"}, client=c)
    assert "no such project" in sink.last_error


def test_sink_management_is_owner_admin_only(client, support_ws, make_user):
    client.set_user(make_user())
    assert client.get(_sinks(support_ws)).status_code == 403


def test_webhook_signature(db, support_ws):
    import hashlib, hmac
    from app.services import progress_sinks
    got = {}
    def handler(req: httpx.Request):
        got["sig"], got["body"] = req.headers.get("x-atlas-signature"), req.content
        return httpx.Response(200)
    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        progress_sinks.post_webhook("https://h.example", {"id": "e"}, {"type": "bearer", "token": "k"}, client=c)
    assert got["sig"] == "sha256=" + hmac.new(b"k", got["body"], hashlib.sha256).hexdigest()


# ── migration 0164: old working-memory plans are copied into the journal plan ──────

def test_migration_copies_run_plans(db, make_issue, owner):
    import importlib.util, pathlib
    from sqlalchemy import text
    from app.models.run_plan import RunPlan
    from app.models.issue_plan import IssuePlanStep
    path = next(pathlib.Path(__file__).resolve().parents[1].glob("alembic/versions/*_0164_agent_work_journal.py"))
    spec = importlib.util.spec_from_file_location("mig0164", path)
    mig = importlib.util.module_from_spec(spec); spec.loader.exec_module(mig)
    issue = make_issue()
    db.add(RunPlan(issue_id=issue.id, repository_id=issue.repository_id, updated_by_id=owner.id,
                   steps=[{"text": "read spec", "status": "done"}, {"text": "build", "status": "todo"}]))
    db.flush()
    db.execute(text(mig.COPY_RUN_PLANS_SQL)); db.execute(text(mig.MARK_COPIED_PLANS_SQL))
    db.expire_all()
    steps = db.query(IssuePlanStep).filter(IssuePlanStep.issue_id == issue.id).order_by(IssuePlanStep.position).all()
    assert [(s.title, s.status) for s in steps] == [("read spec", "done"), ("build", "pending")]
    db.refresh(issue)
    assert issue.plan_version == 1


# ── G. questions in both directions ─────────────────────────────────────────────

def _ask_agent(client, repo, issue, qs):
    return client.post(f"{_base(repo)}/{issue.number}/questions", json={"questions": qs})


def test_person_asks_agent_several_questions(client, repo, make_issue):
    issue = make_issue()
    r = _ask_agent(client, repo, issue, ["Which DB?", "Paginate how?", "Auth needed?"])
    assert r.status_code == 201, r.text
    j = r.json()
    assert j["direction"] == "to_agent" and len(j["questions"]) == 3
    assert {q["status"] for q in j["questions"]} == {"open"} and j["status"] != "waiting"


def test_agent_answer_threads_under_its_question(client, db, repo, make_issue, agent_user, owner):
    issue = make_issue()
    qs = _ask_agent(client, repo, issue, ["Q1", "Q2", "Q3"]).json()["questions"]
    client.set_user(agent_user)
    r = client.post(f"{_base(repo)}/{issue.number}/questions/{qs[1]['id']}/answer", json={"text": "Use cursor pagination"})
    assert r.status_code == 201, r.text
    listing = client.get(f"{_base(repo)}/{issue.number}/questions").json()
    by = {q["question"]: q for q in listing["questions"]}
    assert by["Q2"]["status"] == "answered" and by["Q1"]["status"] == "open" and by["Q3"]["status"] == "open"
    assert [t["body"] for t in by["Q2"]["thread"]] == ["Use cursor pagination"] and by["Q1"]["thread"] == []
    assert listing["counts"]["answered"] == 1 and listing["counts"]["open"] == 2


def test_only_asker_or_admin_person_accepts(client, db, repo, make_issue, agent_user, owner, make_user):
    issue = make_issue()
    q = _ask_agent(client, repo, issue, ["Q"]).json()["questions"][0]
    client.set_user(agent_user)
    ans = client.post(f"{_base(repo)}/{issue.number}/questions/{q['id']}/answer", json={"text": "A"}).json()
    assert client.post(f"{_base(repo)}/{issue.number}/questions/{q['id']}/resolve").status_code == 403   # agent
    client.set_user(make_user())                                                                        # bystander
    assert client.post(f"{_base(repo)}/{issue.number}/questions/{q['id']}/resolve").status_code == 403
    client.set_user(owner)                                                                              # the asker
    r = client.post(f"{_base(repo)}/{issue.number}/questions/{q['id']}/resolve")
    assert r.status_code == 200 and r.json()["status"] == "resolved"
    assert r.json()["accepted_answer_id"] == ans["answer"]["id"]


def test_follow_up_sends_it_back_to_agent(client, db, repo, make_issue, agent_user, owner):
    issue = make_issue()
    q = _ask_agent(client, repo, issue, ["Why Redis?"]).json()["questions"][0]
    client.set_user(agent_user)
    # (No earlier get_feedback here: inside one test transaction every row shares a timestamp.)
    client.post(f"{_base(repo)}/{issue.number}/questions/{q['id']}/answer", json={"text": "Speed"})
    client.set_user(owner)
    r = client.post(f"{_base(repo)}/{issue.number}/questions/{q['id']}/follow-up", json={"text": "What about cost?"})
    assert r.status_code == 201 and r.json()["status"] == "needs_more"
    client.set_user(agent_user)
    fb = client.get(f"{_base(repo)}/{issue.number}/feedback").json()
    assert any(i["kind"] == "followup" and i["body"] == "What about cost?" for i in fb["items"])
    mine = fb["questions_for_you"]
    assert mine[0]["status"] == "needs_more" and mine[0]["follow_ups"] == ["What about cost?"]


def test_open_questions_block_dev_done_answered_only_warn(client, db, repo, make_issue, agent_user, owner):
    issue = make_issue()
    q = _ask_agent(client, repo, issue, ["Must answer"]).json()["questions"][0]
    _claim(db, issue, agent_user)
    client.set_user(agent_user)
    url = f"/api/v1/repos/{repo.owner.username}/{repo.name}/agent/mark-dev-done"
    blocked = client.post(url, params={"issue_number": issue.number})
    assert blocked.status_code == 409
    client.post(f"{_base(repo)}/{issue.number}/questions/{q['id']}/answer", json={"text": "Done"})
    ok = client.post(url, params={"issue_number": issue.number})
    assert ok.status_code == 200, ok.text
    assert ok.json()["warnings"][0]["question_id"] == q["id"]


def test_agent_question_to_person_still_resolves_on_answer(client, db, repo, make_issue, agent_user, owner):
    issue = make_issue()
    _claim(db, issue, agent_user)
    client.set_user(agent_user)
    q = client.post(f"{_base(repo)}/{issue.number}/questions", json={"question": "Ship Friday?", "options": ["Yes", "No"]}).json()
    assert q["direction"] == "to_person" and q["status"] == "waiting"
    client.set_user(owner)
    a = client.post(f"{_base(repo)}/{issue.number}/questions/{q['question']['id']}/answer", json={"choice": "Yes"}).json()
    assert a["question"]["status"] == "resolved" and a["status"] == "in_progress"


def test_person_or_agent_can_write_the_plan_and_author_is_tracked(client, db, repo, make_issue, agent_user, owner):
    issue = make_issue()
    p = client.put(f"{_base(repo)}/{issue.number}/plan", json={"steps": [{"title": "Spec"}, {"title": "Build"}]}).json()
    assert p["written_by"]["username"] == owner.username and p["written_by"]["type"] == "human"
    _claim(db, issue, agent_user)
    client.set_user(agent_user)
    client.patch(f"{_base(repo)}/{issue.number}/plan/steps/1", json={"status": "done"})     # step update ≠ authorship
    assert client.get(f"{_base(repo)}/{issue.number}/plan").json()["written_by"]["username"] == owner.username
    r = client.put(f"{_base(repo)}/{issue.number}/plan", json={"steps": [{"title": "Spec"}, {"title": "Build"}, {"title": "Test"}]})
    assert r.status_code == 200 and r.json()["written_by"]["username"] == agent_user.username
    assert [s["status"] for s in r.json()["steps"]] == ["done", "pending", "pending"]
