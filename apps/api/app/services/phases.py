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
  after_subtasks = true — the phase can't be handed to while the issue has open subtasks

Hand-off rules (rounds.plan_hand_off): an agent can't jump past a person's phase or one that produces
something; a phase that produces something can't be left until it has, in this round; ``requires`` means
those phases were done in this round.

People change tracks and phases; agents may not (``require_human``), except a lead agent setting them on
subtasks it creates (``agent_journal.create_subtasks``). Every change is an issue event.

Hierarchy (§2.3, phase 2): a track may extend one parent — one level. The child starts with the parent's
phases and stores only what differs: a phase it changed (same key), a phase it added (placed after a given
phase), a parent phase it removed. Its phases are the parent's, flattened with those differences; an edit to
the parent flows into it except where it differs. Phases the child inherits keep the parent's order. Setting
or clearing a parent, or deleting a parent, never changes a track's phases.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session, object_session

from ..core.actors import require_human
from ..models.track import PhaseTemplate, Track

OWNER_KINDS = ("agent_role", "agent", "person")
# Suggestions for the settings UI; any short slug is accepted.
ARTIFACT_KINDS = ("apk", "aab", "ipa", "image", "preview_url", "test_report", "screenshot", "log", "other")
CHECK_KINDS = ("unit_tests", "e2e", "device_test", "lint", "ci", "manual_qa", "ac_verification")
MAX_PHASES = 20

TRACK_CHANGED = "Someone else changed this track while you were editing it. Reload to see their version."


def same_stamp(current: Optional[datetime], expected: datetime) -> bool:
    """Is ``expected`` (what the editor was showing) still the track's ``updated_at``? A stamp without a time
    zone is read as UTC. Both sides keep microseconds, so equal means untouched."""
    if current is None:
        return True
    if expected.tzinfo is None:
        expected = expected.replace(tzinfo=timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return current == expected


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
        if p.get("after_subtasks"):
            phase["after_subtasks"] = True     # can't be handed to while the issue has open subtasks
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

def _layers(track: Track, depth: int = 0) -> tuple[list[dict], list[str], list[dict]]:
    """A track's phases flattened over its parent, where each came from (own / inherited / changed / added),
    and the parent's phases it removed ([{key, label}])."""
    own = list(track.phases)
    parent = track.parent if track.parent_track_id else None
    if parent is None or depth > 0:
        return [p.as_dict() for p in own], ["own"] * len(own), []
    base = _layers(parent, depth + 1)[0]
    base_keys = [b["key"] for b in base]
    removed = set(track.removed_phase_keys or [])
    changed = {p.key: p for p in own if p.key in base_keys and p.key not in removed}
    added = [p for p in own if p.key not in changed]
    phases, sources = [], []
    for b in base:
        if b["key"] in removed:
            continue
        if b["key"] in changed:
            phases.append(changed[b["key"]].as_dict())
            sources.append("changed")
        else:
            phases.append(dict(b))
            sources.append("inherited")
    for p in added:   # in their stored order, so a phase added after another added one finds it
        keys = [x["key"] for x in phases]
        at = (0 if p.after_key is None else keys.index(p.after_key) + 1 if p.after_key in keys
              else min(p.position or 0, len(phases)))
        phases.insert(at, p.as_dict())
        sources.insert(at, "added")
    seen: list[str] = []
    for x in phases:   # a phase can only require phases before it
        if x.get("requires"):
            req = [r for r in x["requires"] if r in seen]
            if req:
                x["requires"] = req
            else:
                x.pop("requires")
        seen.append(x["key"])
    gone = [{"key": b["key"], "label": b["label"]} for b in base if b["key"] in removed and b["key"] not in seen]
    return phases, sources, gone


def track_phases(track: Optional[Track]) -> list[dict]:
    """A track's phases, in order — for a child track, its parent's flattened with what it changed."""
    return _layers(track)[0] if track is not None else []


def track_ref(track: Optional[Track]) -> Optional[dict]:
    if track is None:
        return None
    parent = track.parent if track.parent_track_id else None
    return {"id": str(track.id), "key": track.key, "label": track.label,
            "parent": {"id": str(parent.id), "key": parent.key, "label": parent.label} if parent is not None else None}


def children_of(db: Session, track: Track) -> list[Track]:
    return (db.query(Track).filter(Track.parent_track_id == track.id).order_by(Track.sort, Track.label).all())


def track_dict(track: Track) -> dict:
    phases, sources, removed = _layers(track)
    db = object_session(track)
    kids = children_of(db, track) if db is not None else []
    return {**track_ref(track), "is_default": bool(track.is_default), "sort": track.sort,
            # The version stamp: a client sends it back with a phase save (``expected_updated_at``) so the API
            # can tell the person was looking at an old copy.
            "updated_at": track.updated_at.isoformat() if track.updated_at is not None else None,
            "parent_track_id": str(track.parent_track_id) if track.parent_track_id else None,
            "phases": phases, "phase_sources": sources, "removed_phases": removed,
            "children": [{"id": str(c.id), "key": c.key, "label": c.label} for c in kids]}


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
        phases = track_phases(t)
        if phases:
            return {"phases": phases, "source": source, "track": track_ref(t)}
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


def _replace_rows(db: Session, track: Track, rows: list[tuple[dict, Optional[str], int]]) -> None:
    """Replace a track's stored phase rows: (phase, after_key, position) each."""
    for old in list(track.phases):
        track.phases.remove(old)
    db.flush()
    for p, after, pos in rows:
        track.phases.append(PhaseTemplate(position=pos, key=p["key"], label=p["label"], owner=p["owner"],
                                          produces=p.get("produces"), requires=p.get("requires"),
                                          auto=p.get("auto"), after_subtasks=bool(p.get("after_subtasks")),
                                          after_key=after))


def _set_phases(db: Session, track: Track, phases: list[dict]) -> None:
    _replace_rows(db, track, [(p, None, pos) for pos, p in enumerate(phases)])


def _common_keys(a: list[str], b: list[str]) -> set[str]:
    """The keys of the longest run of ``a`` that also appears in ``b`` in the same order."""
    n, m = len(a), len(b)
    dp = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            dp[i][j] = dp[i + 1][j + 1] + 1 if a[i] == b[j] else max(dp[i + 1][j], dp[i][j + 1])
    out, i, j = set(), 0, 0
    while i < n and j < m:
        if a[i] == b[j]:
            out.add(a[i])
            i, j = i + 1, j + 1
        elif dp[i + 1][j] >= dp[i][j + 1]:
            i += 1
        else:
            j += 1
    return out


def _store_child_phases(db: Session, track: Track, phases: list[dict]) -> None:
    """Store a child track's phase list as its differences from the parent: the parent phases it left out
    are removed; a phase that differs from the parent's is changed; a phase the parent hasn't (or one moved
    out of the parent's order) is added after the phase before it. Unchanged ones aren't stored."""
    base = _layers(track.parent, 1)[0]
    by_key = {b["key"]: b for b in base}
    keys = [p["key"] for p in phases]
    kept = _common_keys([b["key"] for b in base], [k for k in keys if k in by_key])
    rows = [(p, keys[i - 1] if i else None, i) for i, p in enumerate(phases)
            if not (p["key"] in kept and p == by_key[p["key"]])]
    track.removed_phase_keys = [b["key"] for b in base if b["key"] not in kept] or None
    _replace_rows(db, track, rows)


def _check_parent(db: Session, track: Optional[Track], parent: Track, workspace_id) -> None:
    """One level: a parent extends nothing, and a track others extend can't extend another."""
    if parent.workspace_id != workspace_id:
        _bad("That track isn't in this workspace")
    if track is not None and parent.id == track.id:
        _bad("A track can't extend itself")
    if parent.parent_track_id is not None:
        _bad(f"{parent.label} already extends {parent.parent.label if parent.parent else 'another track'} — "
             "pick a track that doesn't extend another (one level)")
    if track is not None and children_of(db, track):
        _bad(f"Other tracks extend {track.label}, so it can't extend another (one level)")


def set_parent(db: Session, track: Track, parent: Optional[Track]) -> Track:
    """Extend ``parent`` (or, None, stop extending). The track's phases stay exactly as they are: extending
    stores them as differences from the parent; stopping makes them its own."""
    current = track_phases(track)
    if parent is None:
        if track.parent_track_id is None:
            return track
        track.parent_track_id, track.parent, track.removed_phase_keys = None, None, None
        _set_phases(db, track, current)
    else:
        if track.parent_track_id == parent.id:
            return track
        _check_parent(db, track, parent, track.workspace_id)
        track.parent_track_id, track.parent = parent.id, parent
        _store_child_phases(db, track, current)
    db.flush()
    return track


def create_track(db: Session, workspace_id, *, key: str, label: str, phases=None,
                 is_default: bool = False, sort: Optional[int] = None, parent: Optional[Track] = None) -> Track:
    key = _track_key(key)
    label = (label or "").strip()
    if not label or len(label) > 80:
        _bad("The track needs a name (up to 80 characters)")
    if db.query(Track).filter(Track.workspace_id == workspace_id, Track.key == key).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"A track '{key}' already exists")
    if parent is not None:
        _check_parent(db, None, parent, workspace_id)
    clean = (validate_phases(phases) if phases is not None
             else None if parent is not None else [dict(p) for p in BUILTIN_PHASES])
    first = not db.query(Track.id).filter(Track.workspace_id == workspace_id).first()
    track = Track(workspace_id=workspace_id, key=key, label=label, sort=sort if sort is not None else 0)
    db.add(track)
    db.flush()
    if parent is not None:
        track.parent_track_id, track.parent = parent.id, parent
        if clean is not None:     # else it simply inherits every phase
            _store_child_phases(db, track, clean)
    else:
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
    """Replace the track's phase list (for a child track: its flattened list — what differs from the parent
    is stored). Tracks that extend this one follow the change, except where they differ."""
    clean = validate_phases(phases)
    if track.parent_track_id is not None and track.parent is not None:
        _store_child_phases(db, track, clean)
    else:
        _set_phases(db, track, clean)
    # A phase edit rewrites phase_templates rows and never touches the track row, so the database would not
    # move ``updated_at`` on its own — and the stamp is what tells the next person their copy is old.
    # clock_timestamp() (not now()) so two saves in one second never share a stamp.
    track.updated_at = func.clock_timestamp()
    db.flush()
    db.refresh(track, ["updated_at"])
    return track


def delete_track(db: Session, track: Track) -> None:
    """Delete a track. Tracks that extended it keep the phases they had, now as their own."""
    if track.is_default:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="This is the default track — make another track the default first")
    for child in children_of(db, track):
        set_parent(db, child, None)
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
