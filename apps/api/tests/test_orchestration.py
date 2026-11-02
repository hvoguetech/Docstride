"""Agent orchestration (docs/agent-readiness-plan.md, M4): the durable event log with handler retries,
actor typing + loop guard, cron schedules, the "Run agent" automation action, and Idempotency-Key.

DB-backed; skips when the dev Postgres is unreachable (conftest)."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from app.models.command import Command, CommandInvocation
from app.models.orchestration import CommandSchedule, EventOutbox
from app.services import command_dispatch, cron, event_outbox
from app.services.event_bus import MAX_ATTEMPTS, event_bus


def _mint(client, slug, key="spec_writer"):
    return client.post(f"/api/v1/workspaces/{slug}/agents/{key}/mint-key", json={}).json()["username"]


def _cmds(slug):
    return f"/api/v1/workspaces/{slug}/commands"


def _command(client, db, ws, slug="runme"):
    agent = _mint(client, ws.slug)
    assert client.post(_cmds(ws.slug), json={"slug": slug, "title": slug, "agent_username": agent}).status_code == 201
    return db.query(Command).filter(Command.workspace_id == ws.id, Command.slug == slug).one()


@pytest.fixture()
def scratch_event(monkeypatch):
    """A private event type with controllable handlers (cleaned up after)."""
    name = "test_scratch_event"
    yield name
    event_bus._handlers.pop(name, None)


# ── M4.1 durable event log ───────────────────────────────────────────────────────

def test_event_is_recorded_and_delivered(db, scratch_event):
    seen = []
    event_bus.on(scratch_event, lambda t, d: seen.append(d))
    asyncio.run(event_bus.emit(scratch_event, {"n": 1}))
    row = db.query(EventOutbox).filter(EventOutbox.event_type == scratch_event).one()
    assert seen == [{"n": 1}] and row.status == "delivered" and set(row.handlers.values()) == {"ok"}


def test_failed_handler_is_retried_alone(db, scratch_event):
    calls = {"ok": 0, "flaky": 0}
    broken = {"on": True}

    def ok_handler(t, d):
        calls["ok"] += 1

    def flaky_handler(t, d):
        calls["flaky"] += 1
        if broken["on"]:
            raise RuntimeError("downstream down")

    event_bus.on(scratch_event, ok_handler)
    event_bus.on(scratch_event, flaky_handler)
    asyncio.run(event_bus.emit(scratch_event, {"n": 2}))
    row = db.query(EventOutbox).filter(EventOutbox.event_type == scratch_event).one()
    assert row.status == "pending" and row.next_attempt_at is not None and "downstream down" in row.last_error

    broken["on"] = False
    row.next_attempt_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db.flush()
    out = event_outbox.retry_due(db)
    db.refresh(row)
    assert out["delivered"] >= 1 and row.status == "delivered"
    assert calls == {"ok": 1, "flaky": 2}   # the handler that succeeded was NOT re-run


def test_gives_up_after_max_attempts(db, scratch_event):
    def always_fails(t, d):
        raise RuntimeError("nope")
    event_bus.on(scratch_event, always_fails)
    asyncio.run(event_bus.emit(scratch_event, {}))
    row = db.query(EventOutbox).filter(EventOutbox.event_type == scratch_event).one()
    for _ in range(MAX_ATTEMPTS):
        if row.status != "pending":
            break
        row.next_attempt_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.flush()
        event_outbox.retry_due(db)
        db.refresh(row)
    assert row.status == "failed" and row.attempts == MAX_ATTEMPTS
    assert any(f["id"] == str(row.id) for f in event_outbox.recent_failures(db))


def test_actor_type_is_added(db, scratch_event, agent_user):
    event_bus.on(scratch_event, lambda t, d: None)
    payload = {"actor": {"id": str(agent_user.id), "username": agent_user.username}}
    asyncio.run(event_bus.emit(scratch_event, payload))
    row = db.query(EventOutbox).filter(EventOutbox.event_type == scratch_event).one()
    assert payload["actor"]["user_type"] == "agent" and row.actor_type == "agent"


def test_command_never_triggers_itself(client, db, support_ws):
    cmd = _command(client, db, support_ws, "selfloop")
    client.post(f"{_cmds(support_ws.slug)}/selfloop/triggers", json={"event_key": "issue_status_changed"})
    own = {"workspace_id": str(support_ws.id), "actor": {"id": str(cmd.agent_user_id)}}
    other = {"workspace_id": str(support_ws.id), "actor": {"id": "00000000-0000-0000-0000-000000000001"}}
    assert command_dispatch.on_event("issue_status_changed", own, db=db) == 0
    assert command_dispatch.on_event("issue_status_changed", other, db=db) == 1


# ── M4.2 schedules + Run agent ───────────────────────────────────────────────────

def test_cron_matching():
    t = datetime(2026, 11, 2, 9, 0, tzinfo=timezone.utc)   # a Monday
    assert cron.matches("0 9 * * 1-5", t)
    assert not cron.matches("0 9 * * 0,6", t)
    assert cron.matches("*/15 * * * *", t.replace(minute=45))
    assert not cron.matches("*/15 * * * *", t.replace(minute=7))
    assert cron.matches("0 9 1 * 1", t)                      # dom OR dow when both restricted
    ist = timezone(timedelta(hours=5, minutes=30))          # a local-zone "after" still fires on UTC time
    assert cron.due_between("0 2 * * *", datetime(2026, 11, 2, 6, 30, tzinfo=ist), t.replace(hour=2, minute=0, second=30))
    for bad in ("* * * *", "60 * * * *", "* * * * 8", "*/0 * * * *"):
        with pytest.raises(ValueError):
            cron.parse(bad)


def test_schedule_runs_when_due(client, db, support_ws):
    cmd = _command(client, db, support_ws, "nightly")
    r = client.post(f"{_cmds(support_ws.slug)}/nightly/schedules", json={"cron": "0 2 * * *", "payload": {"scope": "all"}})
    assert r.status_code == 201, r.text
    assert client.post(f"{_cmds(support_ws.slug)}/nightly/schedules", json={"cron": "bad"}).status_code == 422
    sch = db.query(CommandSchedule).filter(CommandSchedule.id == r.json()["id"]).one()
    sch.last_run_at = datetime(2026, 11, 2, 1, 0, tzinfo=timezone.utc)
    db.flush()
    assert command_dispatch.run_due_schedules(db, now=datetime(2026, 11, 2, 1, 30, tzinfo=timezone.utc)) == 0
    assert command_dispatch.run_due_schedules(db, now=datetime(2026, 11, 2, 2, 0, 30, tzinfo=timezone.utc)) == 1
    inv = db.query(CommandInvocation).filter(CommandInvocation.command_id == cmd.id).one()
    assert inv.payload["event"] == "schedule" and inv.payload["data"] == {"scope": "all"}
    # already ran this tick → not again
    assert command_dispatch.run_due_schedules(db, now=datetime(2026, 11, 2, 2, 0, 50, tzinfo=timezone.utc)) == 0


def test_run_agent_automation_action(client, db, support_ws):
    from app.services.automation_engine import AutomationEngine
    cmd = _command(client, db, support_ws, "triage")
    engine = AutomationEngine()
    ev = {"workspace_id": str(support_ws.id), "issue": {"number": 7}, "actor": {"id": "someone"}}
    out = engine.execute_action({"type": "run_agent", "params": {"command": "triage", "input": "label it"}}, ev, db)
    assert out["status"] == "queued"
    inv = db.query(CommandInvocation).filter(CommandInvocation.command_id == cmd.id).one()
    assert inv.payload["input"] == "label it"
    own = dict(ev, actor={"id": str(cmd.agent_user_id)})
    assert engine._action_run_agent({"command": "triage"}, own, db)["status"] == "skipped"


# ── M4.3 Idempotency-Key ──────────────────────────────────────────────────────────

def test_idempotent_create_is_applied_once(client, db, repo, owner):
    from app.models.issue import Issue
    url = f"/api/v1/repos/{owner.username}/{repo.name}/issues"
    h = {"Idempotency-Key": "create-login-bug-1", "X-API-Key": "gpc_test_credential"}
    a = client.post(url, json={"title": "Login fails"}, headers=h)
    b = client.post(url, json={"title": "Login fails"}, headers=h)
    assert a.status_code in (200, 201), a.text
    assert b.status_code == a.status_code and b.json()["number"] == a.json()["number"]
    assert b.headers.get("Idempotent-Replayed") == "true"
    assert db.query(Issue).filter(Issue.repository_id == repo.id, Issue.title == "Login fails").count() == 1
    other = client.post(f"{url}/{a.json()['number']}/comments", json={"body": "x"}, headers=h)
    assert other.status_code == 422


def test_no_key_no_change(client, db, repo, owner):
    from app.models.issue import Issue
    url = f"/api/v1/repos/{owner.username}/{repo.name}/issues"
    client.post(url, json={"title": "Twice"})
    client.post(url, json={"title": "Twice"})
    assert db.query(Issue).filter(Issue.repository_id == repo.id, Issue.title == "Twice").count() == 2
