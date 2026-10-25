"""Agent-first P0.4 — the bead routes behind MCP create_task / close_work behave like /issues:
they emit automation events (issue_created / issue_state_changed / issue_closed) and an agent may
only close an issue it holds the lock on.

DB-backed; skips when the dev Postgres is unreachable (conftest)."""
from __future__ import annotations

import pytest

from app.models.issue import IssueState


@pytest.fixture
def events(monkeypatch):
    from app.services.event_bus import event_bus

    seen: list[tuple[str, dict]] = []

    async def _capture(event_type, payload):
        seen.append((event_type, payload))

    monkeypatch.setattr(event_bus, "emit", _capture)
    return seen


def _tasks(owner, repo) -> str:
    return f"/api/v1/repos/{owner.username}/{repo.name}/tasks"


def test_agent_create_emits_issue_created(client, owner, repo, agent_user, events):
    client.set_user(agent_user)
    r = client.post(f"{_tasks(owner, repo)}/create", json={"title": "Agent-filed bug", "bead_type": "bug"})
    assert r.status_code == 200, r.text
    created = [p for t, p in events if t == "issue_created"]
    assert len(created) == 1
    assert created[0]["issue"]["number"] == r.json()["issue_number"]
    assert created[0]["actor"]["user_type"] == "agent"


def test_agent_close_requires_lock_then_emits(client, owner, repo, agent_user, make_issue, events, db):
    issue = make_issue()
    client.set_user(agent_user)

    r = client.post(f"{_tasks(owner, repo)}/{issue.number}/close", params={"reason": "done"})
    assert r.status_code == 423, r.text
    assert not [t for t, _ in events if t == "issue_closed"]

    issue.is_locked = True
    issue.locked_by_id = agent_user.id
    db.flush()
    r = client.post(f"{_tasks(owner, repo)}/{issue.number}/close", params={"reason": "done"})
    assert r.status_code == 200, r.text
    db.refresh(issue)
    assert issue.state == IssueState.CLOSED
    types = [t for t, _ in events]
    assert "issue_state_changed" in types and "issue_closed" in types
    closed = next(p for t, p in events if t == "issue_closed")
    assert closed["old_state"] == "open" and closed["new_state"] == "closed"


def test_human_close_is_unaffected(client, owner, repo, make_issue, events, db):
    issue = make_issue()
    r = client.post(f"{_tasks(owner, repo)}/{issue.number}/close", params={"reason": "done"})
    assert r.status_code == 200, r.text
    assert "issue_closed" in [t for t, _ in events]
