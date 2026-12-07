"""Repository statuses (see ``models/repository_status.py``): the defaults, the rules and the changes.

Rules
* Predefined statuses (To do, In progress, Waiting, Blocked, Dev done, Closed) can't be renamed, recoloured
  or deleted. To do and Closed can't be hidden; To do is always first and Closed always last.
* Custom statuses go before Closed and can be renamed, recoloured, hidden, reordered and deleted. Deleting one
  that issues are in needs a status to move them to.
* Only the workspace owner or an admin (a person) changes them — or the repository owner when the repository
  has no workspace. Anyone who can open an issue can change its status, to any visible status.
* Hidden statuses get no board column and aren't offered; issues already in one stay there.
"""
import re
from typing import Iterable, List, Optional

from fastapi import HTTPException, status as http
from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from ..core.actors import is_agent_account
from ..models.issue import Issue, IssueState
from ..models.repository_status import STATUS_COLORS, RepositoryStatus
from ..models.workspace import Workspace

OPEN, CLOSED = "open", "closed"
PREDEFINED = (
    (OPEN, "To do", "grey"),
    ("in_progress", "In progress", "blue"),
    ("waiting", "Waiting", "amber"),
    ("blocked", "Blocked", "red"),
    ("dev_done", "Dev done", "purple"),
    (CLOSED, "Closed", "purple"),
)
PREDEFINED_KEYS = tuple(k for k, _, _ in PREDEFINED)
FIXED_KEYS = (OPEN, CLOSED)          # can't be hidden or moved


def _err(code: int, msg: str):
    raise HTTPException(status_code=code, detail=msg)


# ── who may manage ─────────────────────────────────────────────────────────────

def can_manage(db: Session, repository, user) -> bool:
    if user is None or is_agent_account(user):
        return False
    if repository.workspace_id:
        ws = db.get(Workspace, repository.workspace_id)
        if ws is not None:
            if ws.owner_id == user.id:
                return True
            from ..rbac.enforcer import get_user_roles
            roles = get_user_roles(user.username, ws.slug) or []
            return any(r in ("owner", "admin") for r in roles)
    return repository.owner_id == user.id


def require_manager(db: Session, repository, user) -> None:
    if not can_manage(db, repository, user):
        _err(http.HTTP_403_FORBIDDEN, "Only the workspace owner or an admin can change statuses")


# ── reading ────────────────────────────────────────────────────────────────────

def ensure(db: Session, repository_id) -> List[RepositoryStatus]:
    """The repository's statuses in board order, creating any missing predefined rows first."""
    rows = _rows(db, repository_id)
    have = {r.key for r in rows}
    missing = [p for p in PREDEFINED if p[0] not in have]
    if missing:
        values = []
        for key, label, color in missing:
            pos = {OPEN: 0, CLOSED: 10_000}.get(key, PREDEFINED_KEYS.index(key) * 10)
            values.append(dict(repository_id=repository_id, key=key, label=label, color=color,
                               position=pos, predefined=True, hidden=False))
        db.execute(pg_insert(RepositoryStatus).values(values)
                   .on_conflict_do_nothing(index_elements=["repository_id", "key"]))
        db.flush()
        rows = _rows(db, repository_id)
        _renumber(rows)
    return rows


def _rows(db: Session, repository_id) -> List[RepositoryStatus]:
    rows = (db.query(RepositoryStatus).filter(RepositoryStatus.repository_id == repository_id)
            .order_by(RepositoryStatus.position, RepositoryStatus.created_at).all())
    return _fix_ends(rows)


def _fix_ends(rows: List[RepositoryStatus]) -> List[RepositoryStatus]:
    first = [r for r in rows if r.key == OPEN]
    last = [r for r in rows if r.key == CLOSED]
    middle = [r for r in rows if r.key not in FIXED_KEYS]
    return first + middle + last


def _renumber(rows: List[RepositoryStatus]) -> None:
    for i, r in enumerate(rows):
        if r.position != i:
            r.position = i


def column_of(issue_state, issue_status: Optional[str], keys: Iterable[str]) -> str:
    """Which status an issue shows in: closed issues are Closed; an open issue whose status isn't one of this
    repository's statuses (or says closed) shows in To do."""
    st = issue_state.value if hasattr(issue_state, "value") else str(issue_state or "")
    if st == CLOSED:
        return CLOSED
    if issue_status and issue_status != CLOSED and issue_status in set(keys):
        return issue_status
    return OPEN


def counts(db: Session, repository_id, keys: List[str]) -> dict:
    out = {k: 0 for k in keys}
    q = (db.query(Issue.state, Issue.status, func.count(Issue.id))
         .filter(Issue.repository_id == repository_id).group_by(Issue.state, Issue.status))
    for state, st, n in q:
        out[column_of(state, st, keys)] = out.get(column_of(state, st, keys), 0) + n
    return out


def to_dict(r: RepositoryStatus, count: int = 0) -> dict:
    return {"key": r.key, "label": r.label, "color": r.color, "position": r.position,
            "predefined": bool(r.predefined), "hidden": bool(r.hidden),
            "can_hide": r.key not in FIXED_KEYS, "issue_count": count}


def list_payload(db: Session, repository) -> List[dict]:
    rows = ensure(db, repository.id)
    c = counts(db, repository.id, [r.key for r in rows])
    return [to_dict(r, c.get(r.key, 0)) for r in rows]


def find(db: Session, repository_id, key: str) -> RepositoryStatus:
    for r in ensure(db, repository_id):
        if r.key == key:
            return r
    _err(http.HTTP_404_NOT_FOUND, f"No status '{key}' in this repository")


# ── changes (manager only; the router checks) ──────────────────────────────────

def _clean_label(label: str) -> str:
    label = re.sub(r"\s+", " ", (label or "")).strip()
    if not label:
        _err(http.HTTP_422_UNPROCESSABLE_ENTITY, "A status needs a name")
    if len(label) > 40:
        _err(http.HTTP_422_UNPROCESSABLE_ENTITY, "A status name can be at most 40 characters")
    return label


def _check_color(color: str) -> str:
    if color not in STATUS_COLORS:
        _err(http.HTTP_422_UNPROCESSABLE_ENTITY, f"Colour must be one of: {', '.join(STATUS_COLORS)}")
    return color


def _check_unique_label(rows, label: str, except_key: Optional[str] = None) -> None:
    for r in rows:
        if r.key != except_key and r.label.lower() == label.lower():
            _err(http.HTTP_409_CONFLICT, f"There's already a status called '{r.label}'")


def _new_key(rows, label: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")[:16] or "status"
    taken = {r.key for r in rows} | set(PREDEFINED_KEYS)
    key, n = base, 2
    while key in taken:
        key = f"{base[:16 - len(str(n)) - 1]}_{n}"
        n += 1
    return key


def create(db: Session, repository, label: str, color: str = "grey") -> RepositoryStatus:
    rows = ensure(db, repository.id)
    label = _clean_label(label)
    _check_color(color)
    _check_unique_label(rows, label)
    row = RepositoryStatus(repository_id=repository.id, key=_new_key(rows, label), label=label, color=color,
                           predefined=False, hidden=False)
    db.add(row)
    rows = rows[:-1] + [row] + rows[-1:]       # just before Closed
    _renumber(rows)
    db.flush()
    return row


def update(db: Session, repository, key: str, *, label: Optional[str] = None, color: Optional[str] = None,
           hidden: Optional[bool] = None) -> RepositoryStatus:
    rows = ensure(db, repository.id)
    row = next((r for r in rows if r.key == key), None)
    if row is None:
        _err(http.HTTP_404_NOT_FOUND, f"No status '{key}' in this repository")
    if (label is not None or color is not None) and row.predefined:
        if (label is not None and label.strip() != row.label) or (color is not None and color != row.color):
            _err(http.HTTP_409_CONFLICT, f"'{row.label}' is predefined: it can't be renamed or recoloured")
    if label is not None and not row.predefined:
        label = _clean_label(label)
        _check_unique_label(rows, label, except_key=key)
        row.label = label
    if color is not None and not row.predefined:
        row.color = _check_color(color)
    if hidden is not None and bool(hidden) != bool(row.hidden):
        if key in FIXED_KEYS:
            _err(http.HTTP_409_CONFLICT, f"'{row.label}' can't be hidden")
        row.hidden = bool(hidden)
    db.flush()
    return row


def reorder(db: Session, repository, keys: List[str]) -> List[RepositoryStatus]:
    rows = ensure(db, repository.id)
    by_key = {r.key: r for r in rows}
    if len(keys) != len(set(keys)) or set(keys) != set(by_key):
        _err(http.HTTP_422_UNPROCESSABLE_ENTITY, "Send every status of this repository exactly once")
    if keys[0] != OPEN or keys[-1] != CLOSED:
        _err(http.HTTP_409_CONFLICT, "To do stays first and Closed stays last")
    ordered = [by_key[k] for k in keys]
    _renumber(ordered)
    db.flush()
    return ordered


def delete(db: Session, repository, key: str, move_to: Optional[str], actor) -> int:
    """Delete a custom status. Issues in it move to ``move_to`` (required when there are any); returns how many
    moved."""
    rows = ensure(db, repository.id)
    row = next((r for r in rows if r.key == key), None)
    if row is None:
        _err(http.HTTP_404_NOT_FOUND, f"No status '{key}' in this repository")
    if row.predefined:
        _err(http.HTTP_409_CONFLICT, f"'{row.label}' is predefined: it can't be deleted")
    issues = (db.query(Issue).filter(Issue.repository_id == repository.id, Issue.status == key,
                                     Issue.state != IssueState.CLOSED).all())
    if issues:
        target = next((r for r in rows if r.key == move_to), None) if move_to else None
        if target is None or target.key == key:
            _err(http.HTTP_409_CONFLICT,
                 f"{len(issues)} issue{'s are' if len(issues) != 1 else ' is'} in '{row.label}': "
                 "choose a status to move them to")
        if target.hidden:
            _err(http.HTTP_409_CONFLICT, f"'{target.label}' is hidden: move the issues to a visible status")
        for issue in issues:
            apply_status(db, issue, target, actor, row.label)
    # Closed issues that were last in this status just read as Closed.
    (db.query(Issue).filter(Issue.repository_id == repository.id, Issue.status == key)
     .update({Issue.status: CLOSED}, synchronize_session=False))
    db.delete(row)
    db.flush()
    _renumber([r for r in rows if r.key != key])
    db.flush()
    return len(issues)


# ── an issue's status ──────────────────────────────────────────────────────────

def resolve_for_issue(db: Session, repository, key: str, user) -> RepositoryStatus:
    """The status ``key`` as something ``user`` may set: it must exist, and a person can't pick a hidden one
    (an agent may still set a predefined one)."""
    rows = ensure(db, repository.id)
    row = next((r for r in rows if r.key == key), None)
    if row is None:
        _err(http.HTTP_422_UNPROCESSABLE_ENTITY, f"'{key}' isn't a status in this repository")
    if row.hidden and not (row.predefined and is_agent_account(user)):
        _err(http.HTTP_409_CONFLICT, f"'{row.label}' is hidden in this repository")
    return row


def label_of(db: Session, repository_id, key: Optional[str]) -> Optional[str]:
    if not key:
        return key
    row = (db.query(RepositoryStatus)
           .filter(RepositoryStatus.repository_id == repository_id, RepositoryStatus.key == key).first())
    if row is not None:
        return row.label
    return dict((k, l) for k, l, _ in PREDEFINED).get(key, key)


def apply_status(db: Session, issue: Issue, target: RepositoryStatus, actor, old_label: Optional[str] = None):
    """Move one issue to ``target`` (no gates — used when deleting a status) and record it."""
    from . import activity_log
    old_key = column_of(issue.state, issue.status, [target.key, issue.status or OPEN])
    if target.key == CLOSED:
        issue.state = IssueState.CLOSED
    elif issue.state == IssueState.CLOSED:
        issue.state = IssueState.OPEN
    from .issue_status import PERSON, set_status
    set_status(db, issue, target.key, actor=actor, source=PERSON, record=False, force=True)
    issue.version = (issue.version or 1) + 1
    activity_log.record_event(
        db, "status_changed", issue=issue, repository_id=issue.repository_id,
        actor=getattr(actor, "username", None), actor_id=getattr(actor, "id", None),
        old_value=old_key, new_value=target.key, comment=f"{old_label or old_key} was deleted" if old_label else None,
    )
