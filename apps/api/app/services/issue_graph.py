"""Postgres issue dependency graph + agent ready-queue.

Replaces the Dolt ``dependencies`` table and ``ready_issues`` view (services/beads.py)
with first-class Postgres rows. A dependency row
``(issue_id=A, depends_on_issue_id=B, type='blocks')`` means **B blocks A**: A is not
"ready" until B is closed.

All functions take an active SQLAlchemy ``Session`` and never commit — the calling
request handler owns commit/rollback.
"""

import uuid
from typing import List, Optional

from sqlalchemy import case, or_, and_
from sqlalchemy.orm import Session, aliased

from ..models.issue import Issue, IssueState, IssuePriority
from ..models.issue_dependency import IssueDependency


def resolve_issue(db: Session, repository_id, ref: str) -> Optional[Issue]:
    """Resolve a bead-id / spec-section-id / Issue-UUID string to the Issue it maps to.

    The live bead<->issue link is ``Issue.external_ref`` (BeadMapping is dead/unregistered),
    so try ``external_ref`` first, then fall back to the Issue's own UUID id. Scoped to the
    repository so a ref can't resolve across repos.
    """
    if not ref:
        return None
    base = db.query(Issue).filter(Issue.repository_id == repository_id)
    issue = base.filter(Issue.external_ref == str(ref)).first()
    if issue is not None:
        return issue
    # Issue number (agents work by number, e.g. "42"). Digits-only refs try number next.
    s = str(ref).strip()
    if s.isdigit():
        by_num = base.filter(Issue.number == int(s)).first()
        if by_num is not None:
            return by_num
    try:
        as_uuid = uuid.UUID(s)
    except (ValueError, AttributeError, TypeError):
        return None
    return base.filter(Issue.id == as_uuid).first()


def _creates_blocks_cycle(db: Session, issue_id, depends_on_issue_id) -> bool:
    """Would adding (issue_id depends-on depends_on_issue_id) close a cycle in the
    'blocks' subgraph? True iff ``depends_on_issue_id`` can already reach ``issue_id``
    by following 'blocks' edges — i.e. issue_id would end up (transitively) depending
    on itself. Iterative DFS with a visited-set, so it terminates even on a pre-existing
    cycle."""
    target = issue_id
    stack = [depends_on_issue_id]
    seen = set()
    while stack:
        node = stack.pop()
        if node == target:
            return True
        if node in seen:
            continue
        seen.add(node)
        rows = (
            db.query(IssueDependency.depends_on_issue_id)
            .filter(
                IssueDependency.issue_id == node,
                IssueDependency.type == "blocks",
            )
            .all()
        )
        stack.extend(r[0] for r in rows)
    return False


def add_dependency(
    db: Session,
    issue_id,
    depends_on_issue_id,
    type: str = "blocks",
    created_by=None,
) -> IssueDependency:
    """Record that ``issue_id`` depends on (is blocked by) ``depends_on_issue_id``.

    Idempotent: returns the existing edge if one already exists for this
    (issue, depends_on, type) triple. Raises ``ValueError`` on a self-edge or — for
    'blocks' edges — when the edge would create a dependency cycle (which would
    permanently strand the involved issues out of the ready-queue).
    """
    if issue_id == depends_on_issue_id:
        raise ValueError("an issue cannot depend on itself")
    if type == "blocks" and _creates_blocks_cycle(db, issue_id, depends_on_issue_id):
        raise ValueError("dependency would create a cycle")
    existing = (
        db.query(IssueDependency)
        .filter_by(
            issue_id=issue_id,
            depends_on_issue_id=depends_on_issue_id,
            type=type,
        )
        .first()
    )
    if existing is not None:
        return existing
    dep = IssueDependency(
        issue_id=issue_id,
        depends_on_issue_id=depends_on_issue_id,
        type=type,
        created_by=created_by,
    )
    db.add(dep)
    db.flush()
    return dep


def get_dependencies(db: Session, issue_id) -> List[dict]:
    """Blockers of ``issue_id`` (the issues it depends on), enriched with title + state."""
    blocker = aliased(Issue)
    rows = (
        db.query(IssueDependency, blocker)
        .join(blocker, blocker.id == IssueDependency.depends_on_issue_id)
        .filter(IssueDependency.issue_id == issue_id)
        .all()
    )
    return [
        {
            "issue_id": str(dep.issue_id),
            "depends_on_issue_id": str(dep.depends_on_issue_id),
            "type": dep.type,
            "dep_title": b.title,
            "dep_status": b.state.value if hasattr(b.state, "value") else str(b.state),
        }
        for dep, b in rows
    ]


def _issue_row(dep: IssueDependency, other: Issue) -> dict:
    """Serialize the 'other' endpoint of a link edge for the unified links read."""
    return {
        "number": other.number,
        "title": other.title,
        "status": other.state.value if hasattr(other.state, "value") else str(other.state),
        "type": dep.type,
    }


def get_blocking(db: Session, issue_id) -> List[dict]:
    """Issues that ``issue_id`` blocks (it is their blocker) — the reverse of
    get_dependencies. Used for the 'blocks' side of the unified links view."""
    blocked = aliased(Issue)
    rows = (
        db.query(IssueDependency, blocked)
        .join(blocked, blocked.id == IssueDependency.issue_id)
        .filter(IssueDependency.depends_on_issue_id == issue_id,
                IssueDependency.type == "blocks")
        .all()
    )
    return [_issue_row(dep, b) for dep, b in rows]


def get_blocked_by(db: Session, issue_id) -> List[dict]:
    """Blockers of ``issue_id`` (issues it depends on), in the unified link shape — the
    consistent-shape counterpart of get_dependencies for the links view."""
    blocker = aliased(Issue)
    rows = (
        db.query(IssueDependency, blocker)
        .join(blocker, blocker.id == IssueDependency.depends_on_issue_id)
        .filter(IssueDependency.issue_id == issue_id, IssueDependency.type == "blocks")
        .all()
    )
    return [_issue_row(dep, b) for dep, b in rows]


def add_related(db: Session, issue_id, other_id, created_by=None) -> IssueDependency:
    """Create an UNDIRECTED 'related' link between two issues (see-also / related work).

    Order-agnostic + idempotent: an edge in either direction satisfies the link, so we
    never store both (a,b) and (b,a). Unlike 'blocks'/'parent' it implies no ordering or
    gating, so there's no cycle check."""
    if issue_id == other_id:
        raise ValueError("an issue cannot be related to itself")
    existing = (
        db.query(IssueDependency)
        .filter(
            IssueDependency.type == "related",
            or_(
                and_(IssueDependency.issue_id == issue_id,
                     IssueDependency.depends_on_issue_id == other_id),
                and_(IssueDependency.issue_id == other_id,
                     IssueDependency.depends_on_issue_id == issue_id),
            ),
        )
        .first()
    )
    if existing is not None:
        return existing
    dep = IssueDependency(issue_id=issue_id, depends_on_issue_id=other_id,
                          type="related", created_by=created_by)
    db.add(dep)
    db.flush()
    return dep


def get_related(db: Session, issue_id) -> List[dict]:
    """Issues related to ``issue_id`` — 'related' is undirected, so match either endpoint
    and always return the OTHER issue."""
    other = aliased(Issue)
    fwd = (
        db.query(IssueDependency, other)
        .join(other, other.id == IssueDependency.depends_on_issue_id)
        .filter(IssueDependency.type == "related", IssueDependency.issue_id == issue_id)
        .all()
    )
    rev = (
        db.query(IssueDependency, other)
        .join(other, other.id == IssueDependency.issue_id)
        .filter(IssueDependency.type == "related", IssueDependency.depends_on_issue_id == issue_id)
        .all()
    )
    return [_issue_row(dep, o) for dep, o in (fwd + rev)]


def remove_link(db: Session, issue_id, other_id, type: str) -> int:
    """Delete a link between two issues. 'related' is undirected (match either order);
    directed types match issue_id -> other_id. Returns the number of edges removed."""
    if type == "related":
        rows = (
            db.query(IssueDependency)
            .filter(
                IssueDependency.type == "related",
                or_(
                    and_(IssueDependency.issue_id == issue_id,
                         IssueDependency.depends_on_issue_id == other_id),
                    and_(IssueDependency.issue_id == other_id,
                         IssueDependency.depends_on_issue_id == issue_id),
                ),
            )
            .all()
        )
    else:
        rows = (
            db.query(IssueDependency)
            .filter_by(issue_id=issue_id, depends_on_issue_id=other_id, type=type)
            .all()
        )
    for r in rows:
        db.delete(r)
    db.flush()
    return len(rows)


def get_children(db: Session, parent_issue_id) -> List[Issue]:
    """Direct children of an issue via 'parent' edges (issue_id=child, depends_on=parent,
    type='parent'), ordered by issue number. Backs the work-tree rebuild — replaces the
    old Dolt dotted-id (``id LIKE 'parent.%'``) hierarchy."""
    return (
        db.query(Issue)
        .join(IssueDependency, IssueDependency.issue_id == Issue.id)
        .filter(
            IssueDependency.depends_on_issue_id == parent_issue_id,
            IssueDependency.type == "parent",
        )
        .order_by(Issue.number)
        .all()
    )


def get_parent(db: Session, issue_id) -> Optional[Issue]:
    """The parent an issue rolls up to via its 'parent' edge (issue_id=child,
    depends_on=parent, type='parent') — the inverse of get_children. Returns None for a
    top-level issue. If an issue somehow carries more than one 'parent' edge, the
    lowest-numbered parent is returned (deterministic)."""
    return (
        db.query(Issue)
        .join(IssueDependency, IssueDependency.depends_on_issue_id == Issue.id)
        .filter(
            IssueDependency.issue_id == issue_id,
            IssueDependency.type == "parent",
        )
        .order_by(Issue.number)
        .first()
    )


def _creates_parent_cycle(db: Session, child_id, parent_id) -> bool:
    """Would making ``parent_id`` the parent of ``child_id`` close a cycle in the 'parent'
    subgraph? True iff ``child_id`` is already an ancestor of ``parent_id`` (walking up
    parent edges from ``parent_id`` reaches ``child_id``)."""
    seen = set()
    cur = parent_id
    while cur is not None and cur not in seen:
        if cur == child_id:
            return True
        seen.add(cur)
        row = (
            db.query(IssueDependency.depends_on_issue_id)
            .filter(IssueDependency.issue_id == cur, IssueDependency.type == "parent")
            .order_by(IssueDependency.depends_on_issue_id)
            .first()
        )
        cur = row[0] if row else None
    return False


def set_parent(db: Session, child_id, parent_id, created_by=None) -> None:
    """Set (or clear) an issue's parent — single-parent replace. Removes any existing
    'parent' edges for ``child_id`` first, then adds ``(child_id -> parent_id, 'parent')``.
    ``parent_id=None`` detaches the child to top-level. Raises ``ValueError`` on a self-parent
    or a parent-subgraph cycle. Flushes; the caller commits."""
    if parent_id is not None:
        if child_id == parent_id:
            raise ValueError("an issue cannot be its own parent")
        if _creates_parent_cycle(db, child_id, parent_id):
            raise ValueError("that parent would create a cycle in the hierarchy")

    db.query(IssueDependency).filter(
        IssueDependency.issue_id == child_id,
        IssueDependency.type == "parent",
    ).delete(synchronize_session=False)

    if parent_id is not None:
        db.add(IssueDependency(
            issue_id=child_id,
            depends_on_issue_id=parent_id,
            type="parent",
            created_by=created_by,
        ))
    db.flush()


def get_ready_issues(db: Session, repository_id, release_id=None) -> List[Issue]:
    """Open issues in the repo with no still-open ``blocks`` dependency, ordered by
    priority (critical -> low) then created_at. This is the agent work queue and
    replaces the Dolt ``ready_issues`` view.

    When ``release_id`` is given, the queue is scoped to that release — so an agent fleet
    can drain one release (the release-centric planning unit).

    Note: enum columns are compared via the Python enum members (not raw strings) —
    SQLAlchemy persists ``Enum(IssueState)`` as the member *names* ('OPEN'/'CLOSED'),
    so a literal ``'open'`` would not match.
    """
    blocker = aliased(Issue)
    blocking = (
        db.query(IssueDependency.id)
        .join(blocker, blocker.id == IssueDependency.depends_on_issue_id)
        .filter(
            IssueDependency.issue_id == Issue.id,
            IssueDependency.type == "blocks",
            blocker.state != IssueState.CLOSED,
        )
    )
    priority_order = case(
        (Issue.priority == IssuePriority.CRITICAL, 0),
        (Issue.priority == IssuePriority.HIGH, 1),
        (Issue.priority == IssuePriority.NORMAL, 2),
        (Issue.priority == IssuePriority.LOW, 3),
        else_=4,
    )
    q = (
        db.query(Issue)
        .filter(
            Issue.repository_id == repository_id,
            Issue.state == IssueState.OPEN,
            # Exclude work that has left the pickable pool while state is still OPEN:
            #   'blocked'  — an agent flagged the spec inadequate (report_blocker)
            #   'dev_done' — an agent finished + handed off; it awaits HUMAN review/close,
            #                and mark_dev_done releases the lock, so without this filter it
            #                would wrongly re-enter the agent queue.
            # status is a lowercase VARCHAR, so a plain compare is safe (unlike enum
            # 'state'). Both self-heal: a re-claim resets status to 'in_progress'. Keeps
            # the dashboard counts and the queue in agreement.
            #   'waiting'  — an agent asked a person a question and is waiting for the answer
            Issue.status.notin_(("blocked", "dev_done", "waiting")),
            ~blocking.exists(),
        )
    )
    if release_id is not None:
        q = q.filter(Issue.release_id == release_id)
    # Issue.number is the final, deterministic tiebreak: it's assigned monotonically per
    # repo, so equal-priority/equal-created_at issues still order stably (created_at is
    # transaction-constant within one request).
    return q.order_by(priority_order, Issue.created_at, Issue.number).all()
