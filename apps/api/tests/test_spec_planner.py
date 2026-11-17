"""Spec Planner — propose epic + INVEST user stories (BDD ACs) from a spec.

The LLM boundary + key resolver are patched so tests are deterministic/offline. They assert the
real logic: JSON extraction (fenced/prose-wrapped), normalization into the stable shape, the
disabled-without-key path, and endpoint wiring. Propose-only: nothing is created.
"""

import json
import app.services.spec_planner as sp
from app.services import spec_planner


class _Creds:
    api_key = "test-key"
    model = "claude-test"


_PLAN = {
    "epic": {"title": "Slack alerting", "summary": "Post alerts to Slack."},
    "stories": [{
        "title": "Configure Slack webhook", "as_a": "an admin", "i_want": "to add a webhook URL",
        "so_that": "alerts post to our channel", "priority": "high", "type": "user_story",
        "invest_notes": "small, testable",
        "acceptance_criteria": [{"given": "a valid webhook", "when": "an alert fires", "then": "a message is posted"}],
    }],
    "clarifying_questions": ["Which alert severities should notify?"],
}


def _force_key(mp, creds=None):
    """Patch the resolver call ``propose_plan`` really makes — ``effective_creds(db, workspace_id, stage)`` —
    and return the list of (workspace_id, stage) it was called with, so a test can check the planner asks for
    its own stage ("spec_planner") and not another one."""
    calls = []

    def fake(db, workspace_id, stage):
        calls.append((workspace_id, stage))
        return creds or _Creds()

    mp.setattr(sp.ai_stage_resolver, "effective_creds", fake)
    return calls


def test_extract_json_handles_fence_and_prose():
    assert sp._extract_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert sp._extract_json('sure, here:\n{"a": 2}\ndone') == {"a": 2}
    assert sp._extract_json("not json") is None


def test_propose_plan_parses_and_normalizes(db, repo, owner, make_spec_doc, monkeypatch):
    calls = _force_key(monkeypatch)
    monkeypatch.setattr(sp, "call_llm", lambda system, user, **kw: json.dumps(_PLAN))
    doc = make_spec_doc()
    out = spec_planner.propose_plan(db, doc)
    assert [stage for _ws, stage in calls] == ["spec_planner"]   # the planner asks for its own stage, once
    assert out["enabled"] is True
    assert out["epic"]["title"] == "Slack alerting"
    assert len(out["stories"]) == 1
    s = out["stories"][0]
    assert s["as_a"] == "an admin" and s["priority"] == "high"
    assert s["acceptance_criteria"][0]["then"] == "a message is posted"
    assert out["clarifying_questions"] == [
        {"question": "Which alert severities should notify?", "options": [], "multi": False}
    ]


def test_bad_llm_output_is_soft(db, repo, owner, make_spec_doc, monkeypatch):
    _force_key(monkeypatch)
    monkeypatch.setattr(sp, "call_llm", lambda system, user, **kw: "the model rambled, no json")
    out = spec_planner.propose_plan(db, make_spec_doc())
    assert out["enabled"] is True and out["stories"] == []  # never raises


def test_disabled_without_key(db, repo, owner, make_spec_doc, monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", None)   # don't depend on the machine's env
    no_key = type("C", (), {"api_key": None, "model": None})()
    calls = _force_key(monkeypatch, creds=no_key)
    # LLM calls must never happen when there is no key.
    monkeypatch.setattr(sp, "call_llm", lambda *a, **k: (_ for _ in ()).throw(AssertionError("call_llm used")))
    out = spec_planner.propose_plan(db, make_spec_doc())
    # The planner really went through the resolver, asking for its own stage …
    assert calls and calls[0][1] == "spec_planner"
    # … and the reason is actionable: it names the workspace, or says the spec has none (repo-less test spec).
    assert out["enabled"] is False and ("isn't configured" in out["reason"] or "isn't linked to a workspace" in out["reason"])


def test_answers_fed_into_prompt(db, repo, owner, make_spec_doc, monkeypatch):
    _force_key(monkeypatch)
    seen = {}
    monkeypatch.setattr(sp, "call_llm", lambda system, user, **kw: (seen.__setitem__("user", user), json.dumps(_PLAN))[1])
    spec_planner.propose_plan(db, make_spec_doc(), answers=[{"question": "Which channels?", "answer": "#ops"}])
    assert "#ops" in seen["user"] and "Which channels?" in seen["user"]


def test_plan_endpoint(client, owner, repo, make_spec_doc, monkeypatch):
    _force_key(monkeypatch)
    monkeypatch.setattr(sp, "call_llm", lambda system, user, **kw: json.dumps(_PLAN))
    doc = make_spec_doc()
    r = client.post(f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/plan", json={"answers": []})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["enabled"] is True and body["stories"][0]["title"] == "Configure Slack webhook"


def test_create_from_plan(client, owner, repo, make_spec_doc, db):
    from app.models.issue import Issue
    doc = make_spec_doc()
    payload = {
        "epic": {"title": "Slack alerting", "summary": "Post alerts to Slack."},
        "stories": [
            {"title": "Configure webhook", "as_a": "an admin", "i_want": "to add a webhook",
             "so_that": "alerts post", "priority": "urgent",
             "acceptance_criteria": [{"given": "a valid webhook", "when": "an alert fires", "then": "a message posts"}]},
            {"title": "Choose severities", "priority": "low",
             "acceptance_criteria": [{"text": "only high+ severities notify"}]},
        ],
        "create_epic": True,
    }
    r = client.post(f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/plan/create", json=payload)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["created"] == 3 and body["epic"] is not None
    epic_num = body["epic"]["number"]
    story_nums = [s["number"] for s in body["issues"]]
    assert len(story_nums) == 2

    # stories are parented under the epic
    links = client.get(f"/api/v1/repos/{owner.username}/{repo.name}/issues/{story_nums[0]}/links").json()
    assert links["parent"] and links["parent"]["number"] == epic_num

    # priority "urgent" mapped to critical; BDD AC rendered into the body
    iss = db.query(Issue).filter(Issue.number == story_nums[0], Issue.repository_id == repo.id).first()
    prio = iss.priority.value if hasattr(iss.priority, "value") else str(iss.priority)
    assert prio == "critical"
    assert "Given" in iss.body and "Then" in iss.body


def test_create_requires_something(client, owner, repo, make_spec_doc):
    doc = make_spec_doc()
    r = client.post(f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/plan/create",
                    json={"stories": [], "create_epic": False})
    assert r.status_code == 422


def test_plan_stream_endpoint_opens_run_and_dispatches(client, db, owner, repo, make_spec_doc, monkeypatch):
    """POST /plan/stream opens a self-describing spec_planner run (kickoff in engine_input,
    attributed to the repo) and hands run_id only to the dispatcher."""
    from app.models.agent_trace import AgentRun
    from app.tasks import agent_tasks

    calls = []
    monkeypatch.setattr(agent_tasks.execute_agent_run, "delay",
                        lambda *a, **k: calls.append((a, k)))

    doc = make_spec_doc()
    r = client.post(
        f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/plan/stream",
        json={"answers": [{"question": "Which channels?", "answer": "#ops"}]},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "running"
    assert body["stream_url"] == f"/api/v1/runs/{body['run_id']}/stream"

    run = db.query(AgentRun).filter(AgentRun.id == body["run_id"]).first()
    assert run is not None and run.agent_name == "spec-planner"
    assert run.runtime == "spec_planner" and run.repository_id == repo.id
    assert run.engine_input["document_id"] == str(doc.id)
    assert run.engine_input["answers"] == [{"question": "Which channels?", "answer": "#ops"}]

    # Running the planner pins the plan to the source revision AND hard-locks the spec so edits
    # are blocked until a human unlocks (chosen lock-on-plan-run semantics).
    assert run.engine_input["revision_id"] == str(doc.current_revision_id)
    assert body["locked"] is True and body["revision_id"] == str(doc.current_revision_id)
    from app.models.document import Document
    db.expire_all()
    fresh = db.query(Document).filter(Document.id == doc.id).first()
    assert fresh.is_locked is True and fresh.locked_by_id == owner.id

    assert len(calls) == 1
    (args, kwargs) = calls[0]
    assert args == (body["run_id"],) and not kwargs   # thin payload = run_id only


def test_streaming_path_uses_stream_llm_and_forwards_deltas(db, repo, owner, make_spec_doc, monkeypatch):
    """With on_delta set, propose_plan drives stream_llm (not call_llm) and forwards every
    thinking/text fragment to the caller's callback; the parsed plan is unchanged."""
    _force_key(monkeypatch)
    # call_llm must not be touched on the streaming path.
    monkeypatch.setattr(sp, "call_llm", lambda *a, **k: (_ for _ in ()).throw(AssertionError("call_llm used")))

    def fake_stream(system, user, *, model=None, api_key=None, on_delta=None, **kw):
        on_delta("thinking", "weigh personas")
        on_delta("text", json.dumps(_PLAN))
        return json.dumps(_PLAN)
    monkeypatch.setattr(sp, "stream_llm", fake_stream)

    captured = []
    out = spec_planner.propose_plan(db, make_spec_doc(), on_delta=lambda k, t: captured.append((k, t)))
    assert out["enabled"] is True and out["epic"]["title"] == "Slack alerting"
    assert ("thinking", "weigh personas") in captured
    assert captured[-1][0] == "text"


def test_plan_create_persists_structured_acs(client, owner, repo, make_spec_doc, db):
    """/plan/create writes each story's ACs as first-class AcceptanceCriterion rows under a
    SpecSection linked to the story issue (spec→AC→verify, atlas #312) — not just prose."""
    from app.models.document import SpecSection, AcceptanceCriterion, ACStatus
    from app.models.issue import Issue

    doc = make_spec_doc()
    payload = {
        "epic": {"title": "Slack alerting", "summary": "Post alerts to Slack."},
        "stories": [
            {"title": "Configure webhook", "as_a": "an admin", "i_want": "to add a webhook",
             "so_that": "alerts post", "priority": "high",
             "acceptance_criteria": [
                 {"given": "a valid webhook", "when": "an alert fires", "then": "a message posts"},
                 {"text": "an invalid webhook shows an error"},
             ]},
            {"title": "Choose severities", "priority": "low",
             "acceptance_criteria": [{"text": "only high+ severities notify"}]},
        ],
        "create_epic": True,
    }
    r = client.post(f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/plan/create", json=payload)
    assert r.status_code == 200, r.text
    story_nums = [s["number"] for s in r.json()["issues"]]
    assert len(story_nums) == 2

    issues = {n: db.query(Issue).filter(Issue.number == n, Issue.repository_id == repo.id).first()
              for n in story_nums}
    sections = db.query(SpecSection).filter(SpecSection.document_id == doc.id).all()
    by_issue = {sec.linked_issue_id: sec for sec in sections if sec.linked_issue_id}

    # every story issue has its own SpecSection linked back to it
    for n in story_nums:
        assert issues[n].id in by_issue, f"story #{n} has no linked SpecSection"

    # story 1: BDD + free-text ACs persisted as structured rows, not_met, with stable refs
    acs1 = (db.query(AcceptanceCriterion)
            .filter(AcceptanceCriterion.section_id == by_issue[issues[story_nums[0]].id].id)
            .order_by(AcceptanceCriterion.position).all())
    assert len(acs1) == 2
    assert "Given a valid webhook" in acs1[0].description and "Then a message posts" in acs1[0].description
    assert acs1[1].description == "an invalid webhook shows an error"
    assert all(a.status == ACStatus.not_met for a in acs1)
    assert all(a.ref and a.ref.startswith("AC-") for a in acs1)

    # refs are unique across the whole document (3 ACs total across both stories)
    all_refs = [a.ref for a in db.query(AcceptanceCriterion)
                .join(SpecSection, AcceptanceCriterion.section_id == SpecSection.id)
                .filter(SpecSection.document_id == doc.id).all()]
    assert len(all_refs) == len(set(all_refs)) == 3
