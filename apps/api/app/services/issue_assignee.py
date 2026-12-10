"""One person per issue.

An issue has at most one person assigned — the one accountable for it. An agent routed to the issue is also
stored as an assignee (that's how agents pick up work) and doesn't count. Anyone else who should follow the
issue is a subscriber: a person who is replaced or unassigned stays subscribed.

Issues that already had several people assigned keep them until someone edits the assignees; an edit may
remove people from such an issue but not add a second person.
"""
from typing import Iterable, List

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from ..core.actors import is_agent_account

TOO_MANY = "An issue can have only one person assigned. Add anyone else as a subscriber."


def people(users: Iterable) -> list:
    return [u for u in (users or []) if u is not None and not is_agent_account(u)]


def check(new: Iterable, current: Iterable = ()) -> None:
    """Refuse a second person — unless the list only keeps people the issue already had (older issues)."""
    new_people = people(new)
    if len(new_people) <= 1:
        return
    had = {u.id for u in people(current)}
    if not all(u.id in had for u in new_people):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=TOO_MANY)


def keep_subscribed(db: Session, issue, before: Iterable, after: Iterable) -> None:
    """People taken off the issue keep following it as subscribers."""
    from . import issue_subscribers
    still = {u.id for u in (after or [])}
    for u in people(before):
        if u.id not in still:
            issue_subscribers.subscribe(db, issue, u, "assignee")


def assign_person(db: Session, issue, user) -> List:
    """Make ``user`` the issue's person (replacing any other person, who stays subscribed); agents stay."""
    before = list(issue.assignees or [])
    if is_agent_account(user):
        after = before if user in before else before + [user]
    else:
        after = [a for a in before if is_agent_account(a)] + [user]
    issue.assignees = after
    keep_subscribed(db, issue, before, after)
    return after
