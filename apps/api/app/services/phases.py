"""Tracks and phases — what phases does this issue have? (docs/agent-loop-plan.md, step 1)

Resolution (§2.1), first that applies:
  1. the issue's own phase override (``issues.phases``) — set by a person, or by a lead agent on the
     subtasks it creates;
  2. the phases of the issue's track (``issues.track_id``);
  3. the repo's default track;
  4. the workspace's default track;
  5. the built-in fallback: implement (developer agent) → review (person).

A phase is ``{"key", "label", "owner", "produces"?, "requires"?, "auto"?}``:
  owner    = {"kind": "agent_role", "role"} | {"kind": "agent", "username"} | {"kind": "person", "username"?}
  produces = {"artifact": kind} | {"check": kind}   — what the done gate and the next hand-off look for
  requires = earlier phase keys
  auto     = {"command": slug} — a workspace command to run when the phase is handed to (step 2)

People change tracks and phases; agents may not (``require_human``), except a lead agent setting them on
subtasks it creates (``agent_journal.create_subtasks``). Every change is an issue event.
"""
from __future__ import annotations

import re
from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from ..core.actors import require_human
from ..models.track import PhaseTemplate, Track

OWNER_KINDS = ("agent_role", "agent", "person")
# Suggestions for the settings UI; any short slug is accepted.
ARTIFACT_KINDS = ("apk", "aab", "ipa", "image", "preview_url", "test_report", "screenshot", "log", "other")
CHECK_KINDS = ("unit_tests", "e2e", "device_test", "lint", "ci", "manual_qa", "ac_verification")
MAX_PHASES = 12

BUILTIN_PHASES: list[dict] = [
    {"key": "implement", "label": "Implement", "owner": {"kind": "agent_role", "role": "developer"}},
    {"key": "review", "label": "Review", "owner": {"kind": "person"}},
]

_SLUG = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
_COMMAND = re.compile(r"^[a-z0-9][a-z0-9_-]{0,79}$")
_USERNAME = re.compile(r"^[A-Za-z0-9_.-]{1,80}$")


def _bad(detail: str):
    raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=detail)


# ── validation ─────────────────────────────────────────────────────────────────

def _owner(raw, where: str) -> dict:
    if not isinstance(raw, dict):
        _bad(f"{where}: owner must be an object with a kind ({', '.join(OWNER_KINDS)})")
    kind = raw.get("kind")
    if kind == "agent_role":
        role = str(raw.get("role") or "").strip().lower()
        if not _SLUG.match(role):
            _bad(f"{where}: an agent_role owner needs a role, e.g. builder")
        return {"kind": "agent_role", "role": role}
    if kind == "agent":
        name = str(raw.get("username") or "").strip().lstrip("@")
        if not _USERNAME.match(name):
            _bad(f"{where}: an agent owner needs the agent's username")
        return {"kind": "agent", "username": name}
    if kind == "person":
        name = str(raw.get("username") or "").strip().lstrip("@")
        if name and not _USERNAME.match(name):
            _bad(f"{where}: '{name}' isn't a username")
        return {"kind": "person", "username": name} if name else {"kind": "person"}
    _bad(f"{where}: owner kind must be one of {', '.join(OWNER_KINDS)}")


def _produces(raw, where: str) -> Optional[dict]:
    if raw in (None, {}, ""):
        return None
    if not isinstance(raw, dict) or len(raw) != 1 or next(iter(raw)) not in ("artifact", "check"):
        _bad(f"{where}: produces is either {{\"artifact\": kind}} or {{\"check\": kind}}")
    k, v = next(iter(raw.items()))
    v = str(v or "").strip().lower()
    if not _SLUG.match(v):
        _bad(f"{where}: the {k} kind must be a short slug, e.g. {'apk' if k == 'artifact' else 'device_test'}")
    return {k: v}


def validate_phases(raw) -> list[dict]:
    """Normalise a phase list or raise 422 naming the phase and the problem."""
    if not isinstance(raw, list) or not raw:
        _bad("Give at least one phase")
    if len(raw) > MAX_PHASES:
        _bad(f"At most {MAX_PHASES} phases")
    out: list[dict] = []
    seen: list[str] = []
    for i, p in enumerate(raw):
        where = f"Phase {i + 1}"
        if not isinstance(p, dict):
            _bad(f"{where}: must be an object")
        key = str(p.get("key") or "").strip().lower()
        if not _SLUG.match(key):
            _bad(f"{where}: key must be a short slug (a–z, 0–9, _), e.g. device_test")
        if key in seen:
            _bad(f"{where}: the key '{key}' is used twice")
        where = f"Phase '{key}'"
        label = str(p.get("label") or "").strip() or key.replace("_", " ").capitalize()
        if len(label) > 80:
            _bad(f"{where}: the label is longer than 80 characters")
        phase = {"key": key, "label": label, "owner": _owner(p.get("owner"), where)}
        produces = _produces(p.get("produces"), where)
        if produces:
            phase["produces"] = produces
        requires = p.get("requires") or []
        if not isinstance(requires, list) or any(not isinstance(r, str) for r in requires):
            _bad(f"{where}: requires is a list of earlier phase keys")
        missing = [r for r in requires if r not in seen]
        if missing:
            _bad(f"{where}: requires {', '.join(missing)}, which isn't an earlier phase")
        if requires:
            phase["requires"] = list(dict.fromkeys(requires))
        auto = p.get("auto")
        if auto not in (None, {}, ""):
            cmd = str((auto or {}).get("command") or "").strip() if isinstance(auto, dict) else ""
            if not _COMMAND.match(cmd):
                _bad(f"{where}: auto is {{\"command\": \"<workspace command slug>\"}}")
            phase["auto"] = {"command": cmd}
        out.append(phase)
        seen.append(key)
    return out


def _track_key(raw) -> str:
    key = str(raw or "").strip().lower()
    if not _SLUG.match(key):
        _bad("The track key must be a short slug (a–z, 0–9, _), e.g. mobile")
    return key


# ── reads ──────────────────────────────────────────────────────────────────────

def track_phases(track: Optional[Track]) -> list[dict]:
    """A track's own phases, in order (phase 2 adds what it inherits from a parent)."""
    return [p.as_dict() for p in (track.phases if track is not None else [])]


def track_ref(track: Optional[Track]) -> Optional[dict]:
    return {"id": str(track.id), "key": track.key, "label": track.label} if track is not None else None


def track_dict(track: Track) -> dict:
    return {**track_ref(track), "is_default": bool(track.is_default), "sort": track.sort,
            "parent_track_id": str(track.parent_track_id) if track.parent_track_id else None,
            "phases": track_phases(track)}


def list_tracks(db: Session, workspace_id) -> list[Track]:
    return (db.query(Track).filter(Track.workspace_id == workspace_id)
            .order_by(Track.sort, Track.label).all())


def default_track(db: Session, workspace_id) -> Optional[Track]:
    if workspace_id is None:
        return None
    return (db.query(Track).filter(Track.workspace_id == workspace_id, Track.is_default.is_(True))
            .order_by(Track.sort).first())


def _get(db: Session, track_id) -> Optional[Track]:
    return db.get(Track, track_id) if track_id else None


def effective(db: Session, issue, repository) -> dict:
    """The phases in effect for an issue, where they came from, and its track."""
    own = _get(db, issue.track_id)
    repo_track = _get(db, getattr(repository, "default_track_id", None))
    ws_track = default_track(db, getattr(repository, "workspace_id", None))
    track = own or repo_track or ws_track
    if issue.phases:
        return {"phases": list(issue.phases), "source": "issue", "track": track_ref(track)}
    for source, t in (("track", own), ("repo", repo_track), ("workspace", ws_track)):
        if t is not None and t.phases:
            return {"phases": track_phases(t), "source": source, "track": track_ref(t)}
    return {"phases": [dict(p) for p in BUILTIN_PHASES], "source": "builtin", "track": track_ref(track)}


def view(db: Session, issue, repository) -> dict:
    """The phases with a state each, for /next and the page. Until rounds exist (step 2) the first phase
    is current on an open issue; a closed issue has every phase done."""
    eff = effective(db, issue, repository)
    state = getattr(issue.state, "value", issue.state)
    closed = state == "closed"
    steps = [{**p, "state": "done" if closed else ("current" if i == 0 else "pending")}
             for i, p in enumerate(eff["phases"])]
    return {"track": eff["track"], "source": eff["source"], "customized": eff["source"] == "issue",
            "current": None if closed or not steps else steps[0]["key"], "steps": steps}


def _summary(phases: list[dict]) -> str:
    return " → ".join(p.get("label") or p.get("key") for p in phases)


# ── workspace tracks (owner / admin) ───────────────────────────────────────────

def _make_default(db: Session, track: Track) -> None:
    db.query(Track).filter(Track.workspace_id == track.workspace_id, Track.id != track.id,
                           Track.is_default.is_(True)).update({Track.is_default: False}, synchronize_session=False)
    track.is_default = True


def _set_phases(db: Session, track: Track, phases: list[dict]) -> None:
    for old in list(track.phases):
        track.phases.remove(old)
    db.flush()
    for pos, p in enumerate(phases):
        track.phases.append(PhaseTemplate(position=pos, key=p["key"], label=p["label"], owner=p["owner"],
                                          produces=p.get("produces"), requires=p.get("requires"),
                                          auto=p.get("auto")))


def create_track(db: Session, workspace_id, *, key: str, label: str, phases=None,
                 is_default: bool = False, sort: Optional[int] = None) -> Track:
    key = _track_key(key)
    label = (label or "").strip()
    if not label or len(label) > 80:
        _bad("The track needs a name (up to 80 characters)")
    if db.query(Track).filter(Track.workspace_id == workspace_id, Track.key == key).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"A track '{key}' already exists")
    clean = validate_phases(phases) if phases is not None else [dict(p) for p in BUILTIN_PHASES]
    first = not db.query(Track.id).filter(Track.workspace_id == workspace_id).first()
    track = Track(workspace_id=workspace_id, key=key, label=label, sort=sort if sort is not None else 0)
    db.add(track)
    db.flush()
    _set_phases(db, track, clean)
    if is_default or first:
        _make_default(db, track)
    db.flush()
    return track


def ensure_default_track(db: Session, workspace_id) -> Track:
    """The workspace's default track, creating "General" (the built-in phases) when it has none."""
    t = default_track(db, workspace_id)
    if t is not None:
        return t
    existing = db.query(Track).filter(Track.workspace_id == workspace_id, Track.key == "general").first()
    if existing is not None:
        _make_default(db, existing)
        return existing
    return create_track(db, workspace_id, key="general", label="General", is_default=True)


def update_track(db: Session, track: Track, *, label: Optional[str] = None, is_default: Optional[bool] = None,
                 sort: Optional[int] = None) -> Track:
    if label is not None:
        label = label.strip()
        if not label or len(label) > 80:
            _bad("The track needs a name (up to 80 characters)")
        track.label = label
    if sort is not None:
        track.sort = sort
    if is_default is True:
        _make_default(db, track)
    elif is_default is False and track.is_default:
        _bad("Make another track the default instead")
    db.flush()
    return track


def set_track_phases(db: Session, track: Track, phases) -> Track:
    _set_phases(db, track, validate_phases(phases))
    db.flush()
    return track


def delete_track(db: Session, track: Track) -> None:
    if track.is_default:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="This is the default track — make another track the default first")
    db.delete(track)
    db.flush()


# ── repo default and per-issue changes (people) ────────────────────────────────

def _track_in_workspace(db: Session, workspace_id, track_id) -> Optional[Track]:
    if track_id is None:
        return None
    t = db.get(Track, track_id)
    if t is None or t.workspace_id != workspace_id:
        _bad("That track isn't in this project's workspace")
    return t


def set_repo_default_track(db: Session, repository, user, track_id) -> Optional[Track]:
    require_human(user, "Only a person can change a project's default track")
    if repository.workspace_id is None:
        _bad("This project isn't in a workspace, so it has no tracks")
    t = _track_in_workspace(db, repository.workspace_id, track_id)
    repository.default_track_id = t.id if t is not None else None
    db.commit()
    return t


def set_issue_track(db: Session, issue, repository, user, track_id) -> None:
    """Pin the issue to a track, or (None) follow the repo's default again."""
    from . import activity_log
    require_human(user, "Only a person can change an issue's track")
    before = effective(db, issue, repository)
    t = _track_in_workspace(db, repository.workspace_id, track_id) if track_id is not None else None
    if (t.id if t is not None else None) == issue.track_id:
        return
    issue.track_id = t.id if t is not None else None
    issue.version = (issue.version or 1) + 1
    db.flush()
    after = effective(db, issue, repository)
    activity_log.record_event(
        db, "track_changed", issue=issue, actor=user.username, actor_id=user.id,
        old_value=(before["track"] or {}).get("label") or "(none)",
        new_value=(after["track"] or {}).get("label") or "(none)",
        comment=None if t is not None else "Follows the project's default track")
    from .rounds import apply_phase_change   # a round in progress takes the change from its current phase on
    apply_phase_change(db, issue, repository)
    db.commit()


def set_issue_phases(db: Session, issue, repository, user, phases) -> None:
    """Customise this issue's phases, or (None) go back to its track's."""
    from . import activity_log
    require_human(user, "Only a person can change an issue's phases")
    before = effective(db, issue, repository)
    clean = validate_phases(phases) if phases is not None else None
    if clean == (issue.phases or None):
        return
    issue.phases = clean
    issue.version = (issue.version or 1) + 1
    db.flush()
    after = effective(db, issue, repository)
    activity_log.record_event(
        db, "phases_changed", issue=issue, actor=user.username, actor_id=user.id,
        old_value=_summary(before["phases"]), new_value=_summary(after["phases"]),
        comment="Customized for this issue" if clean is not None else "Back to the track's phases")
    from .rounds import apply_phase_change   # a round in progress takes the change from its current phase on
    apply_phase_change(db, issue, repository)
    db.commit()


def find_track(db: Session, repository, track_key) -> Track:
    """A track of the project's workspace by key, or 422."""
    t = (db.query(Track).filter(Track.workspace_id == repository.workspace_id,
                                Track.key == str(track_key).strip().lower()).first()
         if repository.workspace_id is not None else None)
    if t is None:
        _bad(f"No track '{track_key}' in this workspace")
    return t


def apply_to_subtask(db: Session, child, parent, repository, track_key=None, phases=None,
                     inherit: bool = True) -> None:
    """A lead agent (or a person) may set the track and phases on subtasks it creates. Without a track
    the subtask takes its parent's track when ``inherit`` is on."""
    if track_key:
        child.track_id = find_track(db, repository, track_key).id
    elif inherit and parent.track_id:
        child.track_id = parent.track_id
    if phases is not None:
        child.phases = validate_phases(phases)
