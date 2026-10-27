"""Agent-facing bug fixes (agent-safety hardening E1–E5).

DB-backed; skips when the dev Postgres is unreachable (conftest)."""
from __future__ import annotations

import uuid

import pytest

from app.models.group import Group


def _base(repo):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}"


# ── E1: a handler registered twice runs once ──────────────────────────────────────

def test_event_bus_ignores_duplicate_registration():
    import asyncio
    from app.services.event_bus import EventBus
    bus, calls = EventBus(), []
    def h(event, data):
        calls.append(event)
    bus.on("milestone_closed", h)
    bus.on("milestone_closed", h)
    asyncio.run(bus.emit("milestone_closed", {}))
    assert calls == ["milestone_closed"]


def test_milestone_closed_engine_registered_once():
    import app.main  # noqa: F401 — imports every router (both registration sites)
    from app.services.automation_engine import engine
    from app.services.event_bus import event_bus
    handlers = event_bus._handlers.get("milestone_closed", [])
    assert handlers.count(engine.process_event) == 1


# ── E2: "urgent" means critical ─────────────────────────────────────────────────

def test_urgent_priority_is_critical(client, repo, make_issue):
    issue = make_issue()
    r = client.patch(f"{_base(repo)}/issues/{issue.number}", json={"priority": "urgent"})
    assert r.status_code == 200, r.text
    assert r.json()["priority"] == "critical"


# ── E3: report_blocker works on any claimed issue ─────────────────────────────────

def _claim(db, issue, user):
    issue.is_locked, issue.locked_by_id, issue.status = True, user.id, "in_progress"
    issue.lock_reason = f"Claimed by {user.username}"
    db.flush()


def test_general_blocker_sets_blocked_and_keeps_claim(client, db, repo, make_issue, agent_user):
    issue = make_issue()
    _claim(db, issue, agent_user)
    client.set_user(agent_user)
    r = client.post(f"{_base(repo)}/agent/report-blocker", params={"issue_number": issue.number},
                    json={"reason": "Need staging DB credentials"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "blocked" and r.json()["claim_released"] is False
    db.refresh(issue)
    assert issue.status == "blocked" and issue.is_locked is True


def test_blocker_with_release_frees_claim(client, db, repo, make_issue, agent_user):
    issue = make_issue()
    _claim(db, issue, agent_user)
    client.set_user(agent_user)
    r = client.post(f"{_base(repo)}/agent/report-blocker", params={"issue_number": issue.number},
                    json={"reason": "Out of my depth", "release": True})
    assert r.status_code == 200 and r.json()["claim_released"] is True
    db.refresh(issue)
    assert issue.status == "blocked" and issue.is_locked is False


def test_blocker_on_someone_elses_claim_is_423(client, db, repo, make_issue, agent_user, make_user):
    issue = make_issue()
    _claim(db, issue, make_user())
    client.set_user(agent_user)
    r = client.post(f"{_base(repo)}/agent/report-blocker", params={"issue_number": issue.number},
                    json={"reason": "x"})
    assert r.status_code == 423


# ── E4: agent progress emits a status event ───────────────────────────────────────

def test_mark_dev_done_emits_status_event(client, db, repo, make_issue, agent_user, monkeypatch):
    from app.services import event_bus as eb
    seen = []
    async def _emit(event, data):
        seen.append((event, data.get("old_status"), data.get("new_status")))
    monkeypatch.setattr(eb.event_bus, "emit", _emit)
    issue = make_issue()
    _claim(db, issue, agent_user)
    client.set_user(agent_user)
    r = client.post(f"{_base(repo)}/agent/mark-dev-done", params={"issue_number": issue.number})
    assert r.status_code == 200, r.text
    assert ("issue_status_changed", "in_progress", "dev_done") in seen


# ── E5: group / release filters ───────────────────────────────────────────────────

def test_unknown_group_or_release_returns_nothing(client, repo, make_issue):
    make_issue()
    for param in ("group", "release"):
        j = client.get(f"{_base(repo)}/issues", params={param: "does-not-exist"}).json()
        assert j["total"] == 0 and j["issues"] == [] and j["unknown_filter"] == {param: "does-not-exist"}


def test_group_filter_includes_nested_groups(client, db, repo, make_issue):
    parent_id, child_id = uuid.uuid4(), uuid.uuid4()
    p_label, c_label = f"g{parent_id.hex[:12]}", f"g{child_id.hex[:12]}"
    parent = Group(id=parent_id, repository_id=repo.id, name=f"Epic {p_label}", path=p_label, position=0)
    child = Group(id=child_id, repository_id=repo.id, parent_id=parent_id, name=f"Feature {c_label}",
                  path=f"{p_label}.{c_label}", position=0)
    db.add_all([parent, child]); db.flush()
    in_parent, in_child, outside = make_issue(), make_issue(), make_issue()
    in_parent.groups.append(parent); in_child.groups.append(child); db.flush()
    nums = {i["number"] for i in client.get(f"{_base(repo)}/issues", params={"group": parent.name}).json()["issues"]}
    assert in_parent.number in nums and in_child.number in nums and outside.number not in nums
