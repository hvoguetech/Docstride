"""Feedback types (docs/agent-loop-plan.md, step 5 follow-up).

A workspace's kinds of feedback and what each does (see ``models/feedback_type.py`` for the four behaviours).
A feedback item stores only its type's key, so a change here applies to every open note at once.

* Blocker, Should and Nit are built in. Migration 0177 stores them for every existing workspace; for a
  workspace created later they are read from ``BUILTIN_TYPES`` below and stored the first time its types are
  changed, so reading never writes. Built-ins can be edited and hidden, never deleted.
* A custom type can be deleted only while no note uses it; otherwise it is hidden (gone from the Add feedback
  list; old notes keep its name and colour).
* A type that sends work back always blocks closing — a note that sends work back yet lets the issue close
  would contradict itself.
* A project with no workspace uses the three built-ins as defined in code.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, asdict
from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..models.feedback_type import FEEDBACK_TYPE_BEHAVIOURS, FEEDBACK_TYPE_COLORS, FeedbackType

KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,15}$")     # at most 16 characters: feedback_items.severity is String(16)
LABEL_MAX = 40


@dataclass
class TypeView:
    """A type as the rest of the code sees it — a stored row, or a built-in read from code."""
    key: str
    label: str
    color: str = "grey"
    position: int = 0
    is_builtin: bool = False
    hidden: bool = False
    sends_back: bool = False
    blocks_closing: bool = False
    person_only_drop: bool = False
    counts_in_live: bool = False
    id: Optional[str] = None            # None: not stored yet (a built-in of a workspace nobody has changed)


BUILTIN_TYPES = (
    TypeView("blocker", "Blocker", "red", 0, True, False, True, True, True, True),
    TypeView("should", "Should", "amber", 1, True),
    TypeView("nit", "Nit", "grey", 2, True),
)
BUILTIN_KEYS = tuple(t.key for t in BUILTIN_TYPES)


def _bad(detail: str, code: int = status.HTTP_422_UNPROCESSABLE_ENTITY):
    raise HTTPException(status_code=code, detail=detail)


def _view(r: FeedbackType) -> TypeView:
    return TypeView(key=r.key, label=r.label, color=r.color, position=r.position, is_builtin=bool(r.is_builtin),
                    hidden=bool(r.hidden), sends_back=bool(r.sends_back), blocks_closing=bool(r.blocks_closing),
                    person_only_drop=bool(r.person_only_drop), counts_in_live=bool(r.counts_in_live), id=str(r.id))


def _fresh_builtin(key: str) -> TypeView:
    return TypeView(**asdict(next(t for t in BUILTIN_TYPES if t.key == key)))


# ── reads ──────────────────────────────────────────────────────────────────────

def all_types(db: Session, workspace_id) -> list[TypeView]:
    """Every type of the workspace, hidden ones included, in order. Built-ins nobody has stored yet are read
    from code, so a new workspace has them straight away."""
    stored: dict[str, TypeView] = {}
    if workspace_id is not None:
        rows = db.query(FeedbackType).filter(FeedbackType.workspace_id == workspace_id).all()
        stored = {r.key: _view(r) for r in rows}
    for t in BUILTIN_TYPES:
        stored.setdefault(t.key, _fresh_builtin(t.key))
    return sorted(stored.values(), key=lambda t: (t.position, t.key))


def active_types(db: Session, workspace_id) -> list[TypeView]:
    return [t for t in all_types(db, workspace_id) if not t.hidden]


def type_map(db: Session, workspace_id) -> dict[str, TypeView]:
    return {t.key: t for t in all_types(db, workspace_id)}


def type_for(db: Session, workspace_id, key: Optional[str], tmap: Optional[dict] = None) -> TypeView:
    """The type ``key`` names. A key no type has any more (it can't happen through the API, which refuses to
    delete a type in use) reads as a plain grey note with no behaviours."""
    tmap = type_map(db, workspace_id) if tmap is None else tmap
    return tmap.get(key) or TypeView(key=key or "", label=(key or "note"), color="grey")


def keys_with(db: Session, workspace_id, behaviour: str, tmap: Optional[dict] = None) -> set[str]:
    """Keys of the types that have ``behaviour`` on — hidden types included: notes already given keep behaving."""
    assert behaviour in FEEDBACK_TYPE_BEHAVIOURS, behaviour
    tmap = type_map(db, workspace_id) if tmap is None else tmap
    return {k for k, t in tmap.items() if getattr(t, behaviour)}


def workspace_id_of(db: Session, issue) -> Optional[object]:
    from ..models.repository import Repository
    repo = db.get(Repository, issue.repository_id) if getattr(issue, "repository_id", None) else None
    return repo.workspace_id if repo is not None else None


def usage(db: Session, workspace_id) -> dict[str, int]:
    """How many notes (in the workspace's projects) use each type key."""
    from ..models.feedback import FeedbackItem
    from ..models.issue import Issue
    from ..models.repository import Repository
    if workspace_id is None:
        return {}
    rows = (db.query(FeedbackItem.severity, func.count(FeedbackItem.id))
            .join(Issue, Issue.id == FeedbackItem.issue_id)
            .join(Repository, Repository.id == Issue.repository_id)
            .filter(Repository.workspace_id == workspace_id).group_by(FeedbackItem.severity).all())
    return {k: int(n) for k, n in rows}


def type_dict(t: TypeView, used: Optional[int] = None) -> dict:
    out = asdict(t)
    if used is not None:
        out["used"] = used
        out["can_delete"] = (not t.is_builtin) and used == 0
    return out


def list_payload(db: Session, workspace_id) -> list[dict]:
    used = usage(db, workspace_id)
    return [type_dict(t, used.get(t.key, 0)) for t in all_types(db, workspace_id)]


# ── writes (owners and admins; the caller holds the workspace's feedback_types lock) ─────────────────

def ensure_builtins(db: Session, workspace_id) -> None:
    """Store the built-ins a workspace has only in code, so they can be edited."""
    have = {k for (k,) in db.query(FeedbackType.key).filter(FeedbackType.workspace_id == workspace_id)}
    for t in BUILTIN_TYPES:
        if t.key not in have:
            db.add(FeedbackType(workspace_id=workspace_id, key=t.key, label=t.label, color=t.color, position=t.position,
                                is_builtin=True, hidden=False, sends_back=t.sends_back, blocks_closing=t.blocks_closing,
                                person_only_drop=t.person_only_drop, counts_in_live=t.counts_in_live))
    db.flush()


def _row(db: Session, workspace_id, key: str) -> FeedbackType:
    r = (db.query(FeedbackType).filter(FeedbackType.workspace_id == workspace_id, FeedbackType.key == key).first())
    if r is None:
        _bad("Feedback type not found", status.HTTP_404_NOT_FOUND)
    return r


def _label(label) -> str:
    label = " ".join(str(label or "").split())
    if not label:
        _bad("Give the type a name")
    if len(label) > LABEL_MAX:
        _bad(f"The name can be at most {LABEL_MAX} characters")
    return label


def _color(color) -> str:
    color = str(color or "grey").strip().lower()
    if color not in FEEDBACK_TYPE_COLORS:
        _bad(f"colour must be one of {', '.join(FEEDBACK_TYPE_COLORS)}")
    return color


def _behaviours(r: FeedbackType, given: dict) -> None:
    """Apply the behaviours that were sent. Turning Sends back on turns Blocks closing on; asking for Sends
    back with Blocks closing off is refused."""
    for b in FEEDBACK_TYPE_BEHAVIOURS:
        if given.get(b) is not None:
            setattr(r, b, bool(given[b]))
    if r.sends_back and given.get("blocks_closing") is False:
        _bad("A type that sends work back must also block closing")
    if r.sends_back:
        r.blocks_closing = True


def create(db: Session, workspace_id, *, key: str, label: str, color: str = "grey", **behaviours) -> FeedbackType:
    ensure_builtins(db, workspace_id)
    key = str(key or "").strip().lower()
    if not KEY_RE.match(key):
        _bad("The key must be a short slug: a–z, 0–9 and _, starting with a letter, at most 16 characters")
    if db.query(FeedbackType).filter(FeedbackType.workspace_id == workspace_id, FeedbackType.key == key).first():
        _bad("There's already a feedback type with that key", status.HTTP_409_CONFLICT)
    top = db.query(func.max(FeedbackType.position)).filter(FeedbackType.workspace_id == workspace_id).scalar()
    r = FeedbackType(workspace_id=workspace_id, key=key, label=_label(label), color=_color(color),
                     position=(top if top is not None else -1) + 1, is_builtin=False, hidden=False)
    _behaviours(r, behaviours)
    db.add(r)
    db.flush()
    return r


def update(db: Session, workspace_id, key: str, *, label=None, color=None, hidden=None, **behaviours) -> FeedbackType:
    ensure_builtins(db, workspace_id)
    r = _row(db, workspace_id, key)
    if label is not None:
        r.label = _label(label)
    if color is not None:
        r.color = _color(color)
    _behaviours(r, behaviours)
    if hidden is not None:
        if hidden and not r.hidden:
            others = (db.query(FeedbackType).filter(FeedbackType.workspace_id == workspace_id, FeedbackType.key != key,
                                                    FeedbackType.hidden.is_(False)).count())
            if others == 0:
                _bad("Keep at least one type visible, so there is something to choose when giving feedback",
                     status.HTTP_409_CONFLICT)
        r.hidden = bool(hidden)
    db.flush()
    return r


def delete(db: Session, workspace_id, key: str) -> None:
    ensure_builtins(db, workspace_id)
    r = _row(db, workspace_id, key)
    if r.is_builtin:
        _bad("Built-in types can be hidden, not deleted", status.HTTP_409_CONFLICT)
    if usage(db, workspace_id).get(key, 0):
        _bad("Notes already use this type — hide it instead", status.HTTP_409_CONFLICT)
    db.delete(r)
    db.flush()
