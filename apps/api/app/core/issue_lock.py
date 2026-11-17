"""Serialize changes to one issue (or one workspace's tracks) across requests and workers.

Two people, or a person and an agent, acting on the same issue at the same moment must not both "win":
two send-backs must not open two rounds, two builds must not get the same number, two edits from the same
version must not both save. Every write path takes the issue's row lock first, re-reads the issue under it,
and only then checks the state and changes it — the second request waits for the first to commit and then
sees what it did (and usually gets a 409 that explains it).

* The lock is ``FOR NO KEY UPDATE``: it queues writers of the issue but not inserts that only point at it
  (comments, events, checks, builds), so commenting on an issue never waits for someone's hand-off.
* The lock is taken off the event loop. The endpoints are ``async`` but use a blocking DB session: waiting
  for the lock on the event loop would freeze the whole worker, including the request that holds the lock
  and needs the loop to finish — a deadlock that hangs the worker.
* A lock timeout turns any remaining contention into a quick "try again" (409) instead of a hang.
"""
from __future__ import annotations

from fastapi import HTTPException, status
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

LOCK_TIMEOUT = "10s"
BUSY_CODES = ("55P03", "40P01")   # lock_not_available (lock timeout), deadlock_detected


def busy(what: str = "this") -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT,
                         detail=f"Someone else is changing {what} right now — try again in a moment")


def _guard(db: Session, fn, what: str):
    try:
        db.execute(text(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'"))
        return fn()
    except OperationalError as e:
        db.rollback()
        if getattr(getattr(e, "orig", None), "pgcode", None) in BUSY_CODES:
            raise busy(what)
        raise


def lock_row_sync(db: Session, model, row_id, what: str = "this"):
    """For code already running off the event loop (sync endpoints, services called from them)."""
    return _guard(db, lambda: (db.query(model).filter(model.id == row_id)
                               .populate_existing().with_for_update(key_share=True).one()), what)


async def lock_row(db: Session, model, row_id, what: str = "this"):
    """Take ``model`` row ``row_id``'s lock for the rest of the transaction and return it, re-read."""
    return await run_in_threadpool(lock_row_sync, db, model, row_id, what)


async def lock_issue(db: Session, issue):
    """The issue, re-read under its row lock. Call before checking or changing anything about it."""
    from ..models.issue import Issue
    return await lock_row(db, Issue, issue.id, f"#{issue.number}")


def lock_key_sync(db: Session, key: str, what: str = "this") -> None:
    """A named lock held until the transaction ends (Postgres transaction advisory lock)."""
    _guard(db, lambda: db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k)::bigint)"), {"k": key}), what)


async def lock_key(db: Session, key: str, what: str = "this") -> None:
    await run_in_threadpool(lock_key_sync, db, key, what)


async def lock_workspace_tracks(db: Session, workspace) -> None:
    """One change at a time to a workspace's tracks: a child track stores its phases as differences from its
    parent, and only one track is the default, so edits to different tracks can still collide."""
    await lock_key(db, f"tracks:{workspace.id}", "the tracks")
