"""One person per issue (services/issue_assignee.py): a second person is refused (they're added as subscribers
instead), an agent may be routed alongside the person, a replaced person stays subscribed, and issues that
already had several people keep them until edited.

DB-backed; skips when the dev Postgres is unreachable (conftest)."""
from __future__ import annotations

from app.models.issue_subscriber import IssueSubscriber
from app.services import issue_assignee


def _base(repo):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/issues"


def _subs(db, issue):
    return {s.user_id for s in db.query(IssueSubscriber).filter(IssueSubscriber.issue_id == issue.id)}


def test_two_people_are_refused(client, repo, make_issue, make_user):
    issue = make_issue()
    a, b = make_user(), make_user()
    r = client.patch(f"{_base(repo)}/{issue.number}", json={"assignee_ids": [str(a.id), str(b.id)]})
    assert r.status_code == 422
    assert "subscriber" in r.text


def test_creating_with_two_people_is_refused(client, repo, make_user):
    a, b = make_user(), make_user()
    r = client.post(_base(repo), json={"title": "Two people", "assignee_ids": [str(a.id), str(b.id)]})
    assert r.status_code == 422


def test_one_person_and_an_agent_are_fine(client, repo, make_issue, make_user, agent_user):
    issue = make_issue()
    a = make_user()
    r = client.patch(f"{_base(repo)}/{issue.number}", json={"assignee_ids": [str(a.id), str(agent_user.id)]})
    assert r.status_code == 200, r.text
    got = {x["username"]: x.get("user_type") for x in r.json()["assignees"]}
    assert set(got) == {a.username, agent_user.username}
    assert got[agent_user.username] == "agent"


def test_replacing_the_person_keeps_them_subscribed(client, db, repo, make_issue, make_user):
    issue = make_issue()
    a, b = make_user(), make_user()
    assert client.patch(f"{_base(repo)}/{issue.number}", json={"assignee_ids": [str(a.id)]}).status_code == 200
    db.query(IssueSubscriber).filter(IssueSubscriber.issue_id == issue.id, IssueSubscriber.user_id == a.id).delete()
    db.flush()
    assert client.patch(f"{_base(repo)}/{issue.number}", json={"assignee_ids": [str(b.id)]}).status_code == 200
    assert a.id in _subs(db, issue)


def test_older_issues_with_several_people_can_be_edited_down_not_up(client, db, repo, make_issue, make_user):
    issue = make_issue()
    a, b, c = make_user(), make_user(), make_user()
    issue.assignees = [a, b]          # made before the rule
    db.flush()
    base = f"{_base(repo)}/{issue.number}"
    assert client.patch(base, json={"assignee_ids": [str(a.id), str(b.id)]}).status_code == 200   # unchanged
    assert client.patch(base, json={"assignee_ids": [str(a.id), str(c.id)]}).status_code == 422   # a new second
    assert client.patch(base, json={"assignee_ids": [str(a.id)]}).status_code == 200              # down to one


def test_assign_person_replaces_the_person_and_keeps_the_agent(db, make_issue, make_user, agent_user):
    issue = make_issue()
    a, b = make_user(), make_user()
    issue.assignees = [a, agent_user]
    db.flush()
    issue_assignee.assign_person(db, issue, b)
    assert {u.id for u in issue.assignees} == {b.id, agent_user.id}
    assert a.id in _subs(db, issue)
