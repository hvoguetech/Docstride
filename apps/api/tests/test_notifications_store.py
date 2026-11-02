"""Durable in-app notifications (docs/agent-readiness-plan.md, M1.2): the bell's store is a table —
notifications survive restarts, are per person, and are marked read by id."""
from __future__ import annotations

from app.services import notifications as svc


def test_store_list_and_mark_read_by_id(client, db, owner, make_user):
    other = make_user(user_type="human")
    svc.store_notification(db, owner.id, "issue_assigned", "you were assigned #1", {"issue": {"number": 1}})
    svc.store_notification(db, owner.id, "review_requested", "review spec X")
    svc.store_notification(db, other.id, "issue_assigned", "not yours")
    db.flush()

    items = client.get("/api/v1/notifications").json()
    # (one test transaction → identical created_at, so compare as a set)
    assert {i["message"] for i in items} == {"review spec X", "you were assigned #1"}
    assert all(not i["read"] for i in items)
    assert client.get("/api/v1/notifications/unread-count").json()["count"] == 2

    target = next(i for i in items if i["type"] == "issue_assigned")
    assert client.post(f"/api/v1/notifications/{target['id']}/read").status_code == 200
    assert client.get("/api/v1/notifications/unread-count").json()["count"] == 1
    assert client.post("/api/v1/notifications/read-all").json()["marked"] == 1


def test_cannot_mark_someone_elses_notification(client, db, owner, make_user):
    other = make_user(user_type="human")
    n = svc.store_notification(db, other.id, "issue_assigned", "theirs")
    db.flush()
    assert client.post(f"/api/v1/notifications/{n.id}/read").status_code == 404


def test_position_fallback_for_older_clients(client, db, owner):
    svc.store_notification(db, owner.id, "issue_assigned", "only one")
    db.flush()
    assert client.post("/api/v1/notifications/0/read").status_code == 200
    assert client.get("/api/v1/notifications").json()[0]["read"] is True


def test_assignment_event_persists_for_recipient(db, owner, monkeypatch):
    """notify_assignment stores the bell notification in the table (its own session → use the test's)."""
    import asyncio
    monkeypatch.setattr(svc, "SessionLocal", lambda: _NoClose(db))
    asyncio.run(svc.notify_assignment("issue_assigned", {
        "assignee": {"id": str(owner.id), "username": owner.username},
        "issue": {"number": 9, "title": "Fix it"}, "actor": {"username": "pm"}}))
    items = svc.get_notifications(db, owner.id)
    assert items and items[0]["type"] == "issue_assigned" and "#9" in items[0]["message"]


class _NoClose:
    """Wrap the sandboxed test session so the service's close()/commit() stay inside the test txn."""
    def __init__(self, db):
        self._db = db

    def close(self):
        pass

    def __getattr__(self, name):
        return getattr(self._db, name)
