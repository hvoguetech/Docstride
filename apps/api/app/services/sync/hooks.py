"""Commit-listener that enqueues outbound sync on ANY Issue/Comment write. P2 #415.

Rather than hand-wire ``dispatch.push_*`` into ~15 create/update sites across issues.py,
beads_api.py (agent/MCP), agent.py, notes.py, support.py, documents.py, and
automation_engine, a single SQLAlchemy session listener covers them all: it collects
Issue/Comment rows touched in a flush and enqueues a push when that transaction actually
commits (rolled-back work never enqueues).

Safety:
- **Gated** on ``settings.EXTERNAL_TRACKER_SYNC_ENABLED`` (default OFF) — inert, and zero
  impact on the existing test suite, until an operator turns the integration on.
- **Defensive** — bookkeeping errors are swallowed so a sync hiccup can never break an
  unrelated commit. ``dispatch`` itself already swallows broker errors.
- **No echo loop** — the engine only writes ``IssueSyncLink`` rows (not Issue/Comment), so
  its own commits collect nothing; and when P3 inbound updates an atlas Issue to match the
  remote, the resulting push is a no-op because the canonical ``sync_hash`` already matches.
"""

import logging

from sqlalchemy import event
from sqlalchemy.orm import Session

from ...core.config import settings
from ...models.issue import Comment, Issue
from . import dispatch

logger = logging.getLogger(__name__)

_KEY = "_external_sync_pending"


def _collect(session: Session) -> None:
    if not settings.EXTERNAL_TRACKER_SYNC_ENABLED:
        return
    try:
        bucket = session.info.setdefault(_KEY, {"issues": set(), "comments": set()})
        for obj in list(session.new) + list(session.dirty):
            if isinstance(obj, Issue) and obj.id is not None:
                bucket["issues"].add(obj.id)
            elif isinstance(obj, Comment) and obj.id is not None:
                bucket["comments"].add(obj.id)
    except Exception:  # never let sync bookkeeping break the caller's flush
        logger.exception("external-sync: collect failed")


def _emit(session: Session) -> None:
    bucket = session.info.pop(_KEY, None)
    if not bucket:
        return
    try:
        for issue_id in bucket["issues"]:
            dispatch.push_issue(issue_id)
        for comment_id in bucket["comments"]:
            dispatch.push_comment(comment_id)
    except Exception:  # dispatch already swallows, but belt-and-suspenders
        logger.exception("external-sync: emit failed")


def _clear(session: Session) -> None:
    session.info.pop(_KEY, None)


@event.listens_for(Session, "after_flush")
def _after_flush(session, flush_context):
    _collect(session)


@event.listens_for(Session, "after_commit")
def _after_commit(session):
    _emit(session)


@event.listens_for(Session, "after_rollback")
def _after_rollback(session):
    _clear(session)
