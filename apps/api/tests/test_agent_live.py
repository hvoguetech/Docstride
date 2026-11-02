"""Agents live (docs/agent-readiness-plan.md, M6): active agents and what they're on, questions waiting
on you, work handed off for review."""
from __future__ import annotations

import pytest


@pytest.fixture()
def ws_repo(db, repo, support_ws):
    repo.workspace_id = support_ws.id
    db.flush()
    return repo


def _base(repo):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}"


def test_live_view(client, db, ws_repo, support_ws, make_issue, make_user, owner):
    a1, a2 = make_user(user_type="agent"), make_user(user_type="agent")
    working, asking, done = make_issue(), make_issue(), make_issue()
    for iss, ag in ((working, a1), (asking, a2)):
        iss.is_locked, iss.locked_by_id, iss.status = True, ag.id, "in_progress"
    done.status = "dev_done"
    db.flush()
    client.set_user(a1)
    client.post(f"{_base(ws_repo)}/issues/{working.number}/progress", json={"summary": "halfway", "percent": 50})
    client.set_user(a2)
    client.post(f"{_base(ws_repo)}/issues/{asking.number}/questions",
                json={"question": "Ship behind a flag?", "options": ["Yes", "No"], "notify": owner.username})

    client.set_user(owner)
    out = client.get(f"/api/v1/workspaces/{support_ws.slug}/agent-changes/live").json()
    agents = {a["username"]: a for a in out["agents"]}
    assert agents[a1.username]["state"] == "working" and agents[a1.username]["latest"]["percent"] == 50
    assert agents[a1.username]["working_on"]["number"] == working.number
    assert agents[a2.username]["state"] == "waiting_on_people"
    assert out["agents"][0]["username"] == a2.username            # needs-you sorts first
    assert [q["question"] for q in out["waiting_on_you"]] == ["Ship behind a flag?"]
    assert out["waiting_on_you"][0]["options"] == ["Yes", "No"]
    assert any(r["number"] == done.number for r in out["ready_for_review"])
    assert out["summary"]["agents"] == 2 and out["summary"]["questions_for_you"] == 1
