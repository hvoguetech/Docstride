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


def _force_key(mp):
    mp.setattr(sp.workspace_llm, "resolve_for_repository", lambda db, repository: _Creds())


def test_extract_json_handles_fence_and_prose():
    assert sp._extract_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert sp._extract_json('sure, here:\n{"a": 2}\ndone') == {"a": 2}
    assert sp._extract_json("not json") is None


def test_propose_plan_parses_and_normalizes(db, repo, owner, make_spec_doc, monkeypatch):
    _force_key(monkeypatch)
    monkeypatch.setattr(sp, "call_llm", lambda system, user, **kw: json.dumps(_PLAN))
    doc = make_spec_doc()
    out = spec_planner.propose_plan(db, doc)
    assert out["enabled"] is True
    assert out["epic"]["title"] == "Slack alerting"
    assert len(out["stories"]) == 1
    s = out["stories"][0]
    assert s["as_a"] == "an admin" and s["priority"] == "high"
    assert s["acceptance_criteria"][0]["then"] == "a message is posted"
    assert out["clarifying_questions"] == ["Which alert severities should notify?"]


def test_bad_llm_output_is_soft(db, repo, owner, make_spec_doc, monkeypatch):
    _force_key(monkeypatch)
    monkeypatch.setattr(sp, "call_llm", lambda system, user, **kw: "the model rambled, no json")
    out = spec_planner.propose_plan(db, make_spec_doc())
    assert out["enabled"] is True and out["stories"] == []  # never raises


def test_disabled_without_key(db, repo, owner, make_spec_doc, monkeypatch):
    monkeypatch.setattr(sp.workspace_llm, "resolve_for_repository",
                        lambda db, repository: type("C", (), {"api_key": None, "model": None})())
    out = spec_planner.propose_plan(db, make_spec_doc())
    assert out["enabled"] is False and "isn't configured" in out["reason"]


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
