"""Issue subscribers: who hears about changes to an issue (like Linear's subscribers).

People are subscribed when they create, are assigned to, are @mentioned in or comment on an issue; anyone with
access adds or removes subscribers by hand. Subscribers get an in-app notification for comments, status changes,
assignee changes and other edits — never for their own change.

DB-backed; skips when the dev Postgres is unreachable (conftest)."""
from __future__ import annotations

import pytest

from app.models.issue_subscriber import IssueSubscriber
from app.models.notification import Notification
from app.models.repository import RepositoryMember
from app.services import issue_status, issue_subscribers


def _base(repo):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/issues"


def _subs(repo, issue, tail=""):
    return f"{_base(repo)}/{issue.number}/subscribers{tail}"


def _member(db, repo, user):
    db.add(RepositoryMember(repository_id=repo.id, user_id=user.id))
    db.flush()
    return user


def _notes(db, user, type_="issue_update"):
    return db.query(Notification).filter(Notification.recipient_id == user.id, Notification.type == type_).all()


def _subscriber_ids(db, issue):
    return {s.user_id for s in db.query(IssueSubscriber).filter(IssueSubscriber.issue_id == issue.id)}


def test_creating_an_issue_subscribes_its_creator(client, db, repo, owner):
    r = client.post(_base(repo), json={"title": "Subscribe me"})
    assert r.status_code in (200, 201), r.text
    issue_id = r.json()["id"]
    assert {s.user_id for s in db.query(IssueSubscriber).filter(IssueSubscriber.issue_id == issue_id)} == {owner.id}
    got = client.get(f"{_base(repo)}/{r.json()['number']}/subscribers").json()
    assert got["subscribed"] is True and got["subscribers"][0]["reason"] == "creator"


def test_assigning_subscribes_the_assignee_and_tells_the_others(client, db, repo, owner, make_issue, make_user):
    issue = make_issue()
    issue_subscribers.subscribe(db, issue, owner, "creator")
    bob, carol = make_user(), make_user()
    issue_subscribers.subscribe(db, issue, carol, "manual")
    r = client.patch(f"{_base(repo)}/{issue.number}", json={"assignee_ids": [str(bob.id)]})
    assert r.status_code == 200, r.text
    assert bob.id in _subscriber_ids(db, issue)
    assert len(_notes(db, carol)) == 1                  # carol hears about it
    assert _notes(db, owner) == []                      # the person who made the change doesn't


def test_a_comment_subscribes_the_commenter_and_notifies_the_rest(client, db, repo, owner, make_issue, make_user):
    issue = make_issue()
    issue_subscribers.subscribe(db, issue, owner, "creator")
    bob = make_user()
    client.set_user(bob)
    r = client.post(f"{_base(repo)}/{issue.number}/comments", json={"body": "Looks good to me"})
    assert r.status_code == 201, r.text
    assert bob.id in _subscriber_ids(db, issue)
    notes = _notes(db, owner)
    assert len(notes) == 1 and "commented on" in notes[0].message and "Looks good" in notes[0].message
    assert notes[0].data["link"].endswith(f"/issues/{issue.number}")
    assert _notes(db, bob) == []


def test_mentioned_people_are_subscribed_and_get_the_mention_not_a_second_note(client, db, repo, owner,
                                                                              make_issue, make_user):
    issue = make_issue()
    dana = make_user()
    issue_subscribers.subscribe(db, issue, dana, "manual")    # already subscribed: still no duplicate
    erin = make_user()
    r = client.post(f"{_base(repo)}/{issue.number}/comments", json={"body": f"@{erin.username} @{dana.username} see this"})
    assert r.status_code == 201, r.text
    assert {erin.id, dana.id} <= _subscriber_ids(db, issue)
    assert _notes(db, dana) == [] and _notes(db, erin) == []


def test_a_mention_in_the_description_subscribes(client, db, repo, owner, make_issue, make_user):
    issue = make_issue()
    fay = make_user()
    r = client.patch(f"{_base(repo)}/{issue.number}", json={"body": f"cc @{fay.username}"})
    assert r.status_code == 200, r.text
    assert fay.id in _subscriber_ids(db, issue)


def test_status_changes_by_people_agents_and_the_workflow_notify(client, db, repo, owner, make_issue, make_user,
                                                                agent_user):
    issue = make_issue()
    gus = make_user()
    issue_subscribers.subscribe(db, issue, gus, "manual")
    client.patch(f"{_base(repo)}/{issue.number}", json={"status": "in_progress"})
    issue_status.set_status(db, issue, "blocked", actor=agent_user, note="Blocked")
    issue_status.set_status(db, issue, "open", note="Run cancelled")
    msgs = [n.message for n in _notes(db, gus)]
    assert len(msgs) == 3
    assert any("To do → In progress" in m for m in msgs)
    assert any(m.startswith(agent_user.username) for m in msgs)
    assert any(m.startswith("Docstride") for m in msgs)


def test_closing_and_other_edits_notify(client, db, repo, owner, make_issue, make_user):
    issue = make_issue()
    hal = make_user()
    issue_subscribers.subscribe(db, issue, hal, "manual")
    client.patch(f"{_base(repo)}/{issue.number}", json={"title": "New name", "priority": "high"})
    client.patch(f"{_base(repo)}/{issue.number}", json={"state": "closed"})
    msgs = " | ".join(n.message for n in _notes(db, hal))
    assert "renamed" in msgs and "priority" in msgs and "closed" in msgs


def test_anyone_can_add_and_remove_a_member(client, db, repo, owner, make_issue, make_user):
    issue = make_issue()
    ivy = _member(db, repo, make_user())
    r = client.post(_subs(repo, issue), json={"user_id": str(ivy.id)})
    assert r.status_code == 200, r.text
    row = next(s for s in r.json()["subscribers"] if s["user_id"] == str(ivy.id))
    assert (row["reason"], row["added_by"]) == ("manual", owner.username)
    assert len(_notes(db, ivy, "issue_subscribed")) == 1
    # someone else with access removes them
    other = _member(db, repo, make_user())
    client.set_user(other)
    r = client.delete(_subs(repo, issue, f"/{ivy.id}"))
    assert r.status_code == 200 and all(s["user_id"] != str(ivy.id) for s in r.json()["subscribers"])


def test_subscribe_and_unsubscribe_yourself(client, db, repo, owner, make_issue):
    issue = make_issue()
    assert client.post(_subs(repo, issue)).json()["subscribed"] is True
    assert client.delete(_subs(repo, issue, "/me")).json()["subscribed"] is False


def test_non_members_and_agents_cant_be_added(client, db, repo, make_issue, make_user, agent_user):
    issue = make_issue()
    assert client.post(_subs(repo, issue), json={"user_id": str(make_user().id)}).status_code == 404
    _member(db, repo, agent_user)
    assert client.post(_subs(repo, issue), json={"user_id": str(agent_user.id)}).status_code == 422


def test_agents_are_never_subscribed_automatically(db, make_issue, agent_user):
    issue = make_issue()
    assert issue_subscribers.subscribe(db, issue, agent_user, "assignee") is None


def test_agents_cant_change_subscribers(client, repo, make_issue, agent_user):
    issue = make_issue()
    client.set_user(agent_user)
    assert client.post(_subs(repo, issue)).status_code == 403
