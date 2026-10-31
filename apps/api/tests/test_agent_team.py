"""Several agents on one parent issue (docs/agent-readiness-plan.md, M5): routed subtasks, reservation,
the progress gate, the parent's team view, and per-agent lanes.

DB-backed; skips when the dev Postgres is unreachable (conftest)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.models.issue import Issue


def _base(repo):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}"


def _split(client, repo, parent, items):
    r = client.post(f"{_base(repo)}/issues/{parent.number}/subtasks", json={"items": items})
    assert r.status_code == 201, r.text
    return r.json()


def _issue(db, repo, number):
    return db.query(Issue).filter(Issue.repository_id == repo.id, Issue.number == number).one()


def test_subtasks_can_be_routed_to_agents(client, db, repo, make_issue, make_user):
    a1, a2 = make_user(user_type="agent"), make_user(user_type="agent")
    parent = make_issue()
    out = _split(client, repo, parent, [{"title": "API", "assignee": a1.username},
                                        {"title": "Web", "assignee": a2.username}, {"title": "Docs"}])
    by = {c["title"]: c for c in out["created"]}
    assert by["API"]["assignee"] == a1.username and by["Docs"]["assignee"] is None
    assert [u.username for u in _issue(db, repo, by["Web"]["issue_number"]).assignees] == [a2.username]
    bad = client.post(f"{_base(repo)}/issues/{parent.number}/subtasks",
                      json={"items": [{"title": "X", "assignee": "nobody-here"}]})
    assert bad.status_code == 422


def test_routed_subtask_is_reserved_for_its_agent(client, db, repo, make_issue, make_user):
    mine, other = make_user(user_type="agent"), make_user(user_type="agent")
    parent = make_issue()
    num = _split(client, repo, parent, [{"title": "Only mine", "assignee": mine.username}])["created"][0]["issue_number"]

    client.set_user(other)
    queue = client.get(f"{_base(repo)}/tasks/queue").json()["tasks"]
    assert all(t["issue_number"] != num for t in queue)
    r = client.post(f"{_base(repo)}/agent/claim-issue", params={"issue_number": num}, json={})
    assert r.status_code == 409 and mine.username in r.json()["detail"]

    client.set_user(mine)
    queue = client.get(f"{_base(repo)}/tasks/queue").json()["tasks"]
    hit = next(t for t in queue if t["issue_number"] == num)
    assert hit["assigned_to_you"] is True and queue[0]["issue_number"] == num   # routed work first
    assert client.post(f"{_base(repo)}/agent/claim-issue", params={"issue_number": num}, json={}).status_code == 200


def test_agents_report_only_on_work_they_hold(client, db, repo, make_issue, agent_user, make_user):
    issue = make_issue()
    url = f"{_base(repo)}/issues/{issue.number}/progress"
    client.set_user(agent_user)
    r = client.post(url, json={"summary": "drive-by update"})
    assert r.status_code == 403 and "Claim issue" in r.json()["detail"]
    issue.is_locked, issue.locked_by_id = True, agent_user.id
    db.flush()
    assert client.post(url, json={"summary": "working on it"}).status_code == 201
    intruder = make_user(user_type="agent")
    client.set_user(intruder)
    r = client.post(url, json={"summary": "me too"})
    assert r.status_code == 403 and agent_user.username in r.json()["detail"]


def test_team_view_shows_each_subtask_lane(client, db, repo, make_issue, make_user):
    a1, a2, a3 = (make_user(user_type="agent") for _ in range(3))
    parent = make_issue()
    created = _split(client, repo, parent, [{"title": "API", "assignee": a1.username},
                                            {"title": "Web", "assignee": a2.username},
                                            {"title": "Migrate", "assignee": a3.username},
                                            {"title": "Docs"}])["created"]
    n = {c["title"]: c["issue_number"] for c in created}

    api = _issue(db, repo, n["API"])
    api.is_locked, api.locked_by_id, api.status = True, a1.id, "in_progress"
    web = _issue(db, repo, n["Web"])
    web.is_locked, web.locked_by_id, web.status = True, a2.id, "in_progress"
    mig = _issue(db, repo, n["Migrate"])
    mig.is_locked, mig.locked_by_id, mig.status = True, a3.id, "in_progress"
    mig.locked_at = datetime.now(timezone.utc) - timedelta(hours=2)   # claimed long ago, never reported
    db.flush()

    client.set_user(a1)
    client.put(f"{_base(repo)}/issues/{n['API']}/plan", json={"steps": [{"title": "Model"}, {"title": "Routes"}]})
    client.post(f"{_base(repo)}/issues/{n['API']}/progress", json={"summary": "model done", "step": "1", "percent": 40})
    client.set_user(a2)
    client.post(f"{_base(repo)}/issues/{n['Web']}/questions", json={"question": "Tabs or a modal?", "options": ["Tabs", "Modal"]})

    client.set_user(parent.author if hasattr(parent, "author") and parent.author else a1)
    team = client.get(f"{_base(repo)}/issues/{parent.number}/team").json()
    lanes = {l["title"]: l for l in team["lanes"]}
    assert lanes["API"]["state"] == "working" and lanes["API"]["agent"]["username"] == a1.username
    assert lanes["API"]["latest"]["percent"] == 40 and lanes["API"]["current_step"]["title"] == "Model"
    assert lanes["Web"]["state"] == "waiting_on_people" and lanes["Web"]["questions_waiting_on_people"] == 1
    assert lanes["Migrate"]["state"] == "stuck" and lanes["Migrate"]["stuck"] is True
    assert lanes["Docs"]["state"] == "unclaimed" and lanes["Docs"]["agent"] is None
    r = team["rollup"]
    assert r["total"] == 4 and r["working"] == 1 and r["waiting_on_people"] == 1 and r["stuck"] == 1 and r["agents"] == 3


def test_issue_shows_a_lane_per_reporting_agent(client, db, repo, make_issue, make_user):
    a1, a2 = make_user(user_type="agent"), make_user(user_type="agent")
    issue = make_issue()
    issue.assignees = [a1, a2]                      # e.g. an implementer and a reviewer agent
    issue.is_locked, issue.locked_by_id = True, a1.id
    db.flush()
    url = f"{_base(repo)}/issues/{issue.number}/progress"
    client.set_user(a1)
    client.post(url, json={"summary": "implementing"})
    client.set_user(a2)
    client.post(url, json={"summary": "reviewing the diff"})
    client.set_user(a1)
    client.post(url, json={"summary": "addressed review"})
    from app.models.issue import Comment   # one test transaction → equal timestamps; order them explicitly
    t0 = datetime.now(timezone.utc)
    for i, body in enumerate(("implementing", "reviewing the diff", "addressed review")):
        c = db.query(Comment).filter(Comment.issue_id == issue.id, Comment.body == body).one()
        c.created_at = t0 + timedelta(seconds=i)
    db.flush()
    lanes = client.get(f"{_base(repo)}/issues/{issue.number}").json()["agent_lanes"]
    assert [l["actor"]["username"] for l in lanes] == [a1.username, a2.username]
    mine = next(l for l in lanes if l["actor"]["username"] == a1.username)
    assert mine["summary"] == "addressed review" and mine["holds_claim"] is True
