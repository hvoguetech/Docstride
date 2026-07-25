"""Atomic per-repo issue-number allocation (atlas #420).

`MAX(number)+1` read-then-write races under concurrent creation (the multi-agent case): two
callers read the same MAX and mint the SAME number, and there is no unique constraint to catch
it. This serializes allocation per repository with a Postgres **transaction advisory lock** —
held until the caller's transaction commits — so every create path that routes through here
gets a distinct, sequential number. (A unique constraint on ``(repository_id, number)`` is the
intended hard backstop — see #420; this is the allocation half.)
"""

from __future__ import annotations

from sqlalchemy import func, text
from sqlalchemy.orm import Session

from ..models.issue import Issue


def allocate_issue_number(db: Session, repository_id) -> int:
    """Return the next issue number for ``repository_id``, serialized per-repo.

    MUST be called inside the same transaction that inserts the issue: the advisory lock is
    released on commit/rollback, so allocate → insert → commit is atomic against concurrent
    allocators. Acquiring the lock is re-entrant within a transaction, so callers minting a
    BATCH (e.g. an epic + its stories) can call this once and then increment locally — the lock
    stays held for the rest of the transaction.
    """
    # Transaction-scoped advisory lock keyed on the repo. hashtext() -> int4, cast to bigint for
    # the single-arg pg_advisory_xact_lock signature.
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:k)::bigint)"),
        {"k": f"issue_number:{repository_id}"},
    )
    current = (
        db.query(func.max(Issue.number))
        .filter(Issue.repository_id == repository_id)
        .scalar()
    )
    return (current or 0) + 1
