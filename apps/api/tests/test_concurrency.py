"""Concurrent changes to one issue (core/issue_lock.py, main.py).

Every write to an issue takes the issue's lock first, so two requests changing the same issue run one after
the other and the second sees what the first did. These tests use real, separate database connections
(not the per-test sandbox) because a lock only matters between two of them; they take named advisory locks
and write nothing.

What each endpoint does once it runs second (409 for a second send-back, a stale edit, …) is covered by
that endpoint's own tests; the many-request races against a multi-worker server are exercised by the race
harness described in the PR.
"""
from __future__ import annotations

import asyncio
import uuid
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import event
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from app.core import issue_lock
from app.core.database import engine
from app.models.issue import Issue


def _key():
    return f"test:{uuid.uuid4()}"


def test_a_second_writer_waits_then_gets_a_clear_409(monkeypatch):
    monkeypatch.setattr(issue_lock, "LOCK_TIMEOUT", "200ms")
    key = _key()
    with Session(engine) as a, Session(engine) as b:
        issue_lock.lock_key_sync(a, key)
        with pytest.raises(HTTPException) as e:
            issue_lock.lock_key_sync(b, key, "#12")
        assert e.value.status_code == 409
        assert e.value.detail == "Someone else is changing #12 right now — try again in a moment"
        a.rollback()                               # the first request finishes …
        issue_lock.lock_key_sync(b, key)           # … and the next one gets the lock
        b.rollback()


def test_waiting_for_the_lock_leaves_the_worker_free():
    """The wait runs off the event loop: the worker keeps serving (here: a ticker) while one request waits,
    so the request holding the lock can always finish — waiting on the loop used to hang the worker."""
    key = _key()

    async def scenario():
        with Session(engine) as a, Session(engine) as b:
            issue_lock.lock_key_sync(a, key)
            ticks = 0

            async def ticker():
                nonlocal ticks
                while True:
                    await asyncio.sleep(0.02)
                    ticks += 1

            t = asyncio.create_task(ticker())
            waiter = asyncio.create_task(issue_lock.lock_key(b, key))
            await asyncio.sleep(0.3)
            assert not waiter.done() and ticks >= 5
            a.rollback()
            await asyncio.wait_for(waiter, 5)
            t.cancel()
            b.rollback()

    asyncio.run(scenario())


def test_the_issue_lock_doesnt_hold_up_comments(db, make_issue):
    """``FOR NO KEY UPDATE``: it queues other writers of the issue, not rows that only point at it."""
    issue = make_issue()
    seen = []

    def grab(conn, cursor, statement, *args):
        seen.append(statement)

    event.listen(db.connection(), "before_cursor_execute", grab)
    try:
        locked = issue_lock.lock_row_sync(db, Issue, issue.id, "#1")
    finally:
        event.remove(db.connection(), "before_cursor_execute", grab)
    assert locked is issue
    assert any("FOR NO KEY UPDATE" in s for s in seen) and any("lock_timeout" in s for s in seen)


def _answer(exc):
    from app.main import _sqlalchemy_error_handler
    request = SimpleNamespace(method="POST", url=SimpleNamespace(path="/api/v1/x"))
    return asyncio.run(_sqlalchemy_error_handler(request, exc))


class _PgError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.pgcode = code


@pytest.mark.parametrize("code", ["55P03", "40P01", "40001"])
def test_lock_timeouts_and_deadlocks_answer_409_not_500(code):
    r = _answer(OperationalError("UPDATE issues …", {}, _PgError(code)))
    assert r.status_code == 409 and b"try again" in r.body


def test_a_duplicate_from_a_race_answers_409():
    r = _answer(IntegrityError("INSERT …", {}, _PgError("23505")))
    assert r.status_code == 409 and b"already exists" in r.body


def test_other_database_errors_still_answer_500():
    assert _answer(OperationalError("SELECT 1", {}, _PgError("08006"))).status_code == 500


def test_every_connection_bounds_its_lock_waits():
    with engine.connect() as c:
        assert c.exec_driver_sql("SHOW lock_timeout").scalar() == "15s"
