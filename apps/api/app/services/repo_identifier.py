"""Project identifiers: the short key in front of every issue number (DP-9), like Linear's team key.

Each project (repository) has one identifier: 2–6 characters, capital letters and digits, starting with a letter.
It's unique across all projects — workspace and personal alike — so a key like DP-9 always means one issue,
whichever projects a person can see side by side. When an owner or admin changes it, the old one is kept as an alias so links, search and commit messages with the old ID still work.

The issue ID is simply ``f"{identifier}-{number}"`` — existing per-project numbers are kept, nothing is renumbered.
"""
from __future__ import annotations

import re
from typing import Iterable, Optional

from sqlalchemy.orm import Session

IDENT_RE = re.compile(r"^[A-Z][A-Z0-9]{1,5}$")
# KEY-N anywhere in text (commit messages, branch names like feature/dp-9-fix, search).
KEY_RE = re.compile(r"(?<![\w.#-])([A-Za-z][A-Za-z0-9]{1,5})-(\d+)(?![\w])", re.IGNORECASE)


def normalize(value: Optional[str]) -> str:
    return (value or "").strip().upper()


def is_valid(value: str) -> bool:
    return bool(IDENT_RE.match(value or ""))


def _words(name: str) -> list[str]:
    # Split on spaces, dots, hyphens and underscores, and on camelCase / letter→digit boundaries.
    spaced = re.sub(r"([a-z])([A-Z])", r"\1 \2", name or "")
    return [w for w in re.split(r"[\s._\-]+", spaced) if w]


def suggest_base(name: str) -> str:
    """Several words → initials ("Cloud Platforms" → CP, "demo-project" → DP); one word → its first three letters
    ("Analytics" → ANA). Always starts with a letter; at least two characters."""
    words = [re.sub(r"[^A-Za-z0-9]", "", w) for w in _words(name)]
    words = [w for w in words if w]
    if len(words) >= 2:
        base = "".join(w[0] for w in words)[:6]
    elif words:
        base = words[0][:3]
    else:
        base = "PRJ"
    base = base.upper()
    base = re.sub(r"^[^A-Z]+", "", base) or "P" + base
    if len(base) < 2:
        letters = re.sub(r"[^A-Z0-9]", "", (words[0] if words else "PR").upper())
        base = (base + letters[1:2] + "X")[:2] if len(letters) < 2 else letters[:2]
    return base[:6]


def _scope_filter(q, model, workspace_id, owner_id):
    # Identifiers are unique across every project (workspace and personal): someone can see personal projects
    # and several workspaces' projects side by side, so a narrower scope would let two projects share a key.
    # The arguments stay so callers don't change if the scope is ever narrowed again.
    return q


def taken(db: Session, ident: str, *, workspace_id, owner_id, exclude_repo_id=None) -> bool:
    """True when another project already uses ``ident`` (or kept it as an old alias). Identifiers are unique
    across all projects; callers never say which project holds it."""
    from ..models.repository import Repository, RepositoryIdentifierAlias
    q = _scope_filter(db.query(Repository.id), Repository, workspace_id, owner_id).filter(Repository.identifier == ident)
    if exclude_repo_id is not None:
        q = q.filter(Repository.id != exclude_repo_id)
    if q.first() is not None:
        return True
    aq = (_scope_filter(db.query(Repository.id).join(RepositoryIdentifierAlias,
                                                    RepositoryIdentifierAlias.repository_id == Repository.id),
                        Repository, workspace_id, owner_id)
          .filter(RepositoryIdentifierAlias.identifier == ident))
    if exclude_repo_id is not None:
        aq = aq.filter(Repository.id != exclude_repo_id)
    return aq.first() is not None


def candidates(name: str) -> Iterable[str]:
    base = suggest_base(name)
    yield base
    letters = re.sub(r"[^A-Z]", "", normalize(name))
    for ch in letters:
        if len(base) < 6:
            yield (base + ch)[:6]
    for d in range(2, 100):
        yield (base[: 6 - len(str(d))] + str(d))


def suggest(db: Session, name: str, *, workspace_id, owner_id, exclude_repo_id=None) -> str:
    for c in candidates(name):
        if is_valid(c) and not taken(db, c, workspace_id=workspace_id, owner_id=owner_id,
                                     exclude_repo_id=exclude_repo_id):
            return c
    return suggest_base(name)


def issue_key(identifier: Optional[str], number: int) -> str:
    return f"{identifier}-{number}" if identifier else f"#{number}"


def find_repositories(db: Session, ident: str, *, workspace_id=None):
    """Projects whose identifier (or an old alias) is ``ident`` — optionally only in one workspace."""
    from ..models.repository import Repository, RepositoryIdentifierAlias
    ident = normalize(ident)
    q = db.query(Repository).filter(Repository.identifier == ident)
    if workspace_id is not None:
        q = q.filter(Repository.workspace_id == workspace_id)
    out = q.all()
    if not out:
        aq = (db.query(Repository).join(RepositoryIdentifierAlias,
                                       RepositoryIdentifierAlias.repository_id == Repository.id)
              .filter(RepositoryIdentifierAlias.identifier == ident))
        if workspace_id is not None:
            aq = aq.filter(Repository.workspace_id == workspace_id)
        out = aq.all()
    return out
