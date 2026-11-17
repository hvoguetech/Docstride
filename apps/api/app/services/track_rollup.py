"""Roll-ups by track (docs/agent-loop-plan.md §2.3, phase 2): open issues per track, with a child track's
issues counted under its parent as well — for Agents live and the daily digest.

An issue's track is the one it resolves to (its own, else its project's default, else the workspace
default). Per track: open issues, how many are in a round, how many wait on people (handed off for review,
or waiting on an answer) and the open blocker feedback items (step 5).
"""
from __future__ import annotations

from sqlalchemy import func
from sqlalchemy.orm import Session

ZERO = {"open": 0, "in_round": 0, "waiting_on_people": 0, "open_blockers": 0}


def _add(a: dict, b: dict) -> dict:
    return {k: a[k] + b[k] for k in ZERO}


def rollup(db: Session, repo_ids: list) -> list[dict]:
    """[{track, open, in_round, waiting_on_people, open_blockers, children: [{track, …}]}] — parents first
    (their counts include their children), only tracks with open issues."""
    from ..models.feedback import RESOLVED_STATUSES, FeedbackItem
    from ..models.issue import Issue, IssueState
    from ..models.repository import Repository
    from ..models.round import IssueRound
    from ..models.track import Track
    from .phases import default_track
    if not repo_ids:
        return []
    repos = {r.id: r for r in db.query(Repository).filter(Repository.id.in_(repo_ids)).all()}
    ws_ids = {r.workspace_id for r in repos.values() if r.workspace_id}
    if not ws_ids:
        return []
    tracks = {t.id: t for t in db.query(Track).filter(Track.workspace_id.in_(ws_ids)).all()}
    ws_default = {w: default_track(db, w) for w in ws_ids}
    issues = (db.query(Issue.id, Issue.repository_id, Issue.track_id, Issue.status)
              .filter(Issue.repository_id.in_(list(repos)), Issue.state == IssueState.OPEN).all())
    ids = [i[0] for i in issues]
    if not ids:
        return []
    in_round = {iid for (iid,) in db.query(IssueRound.issue_id)
                .filter(IssueRound.issue_id.in_(ids), IssueRound.closed_at.is_(None)).distinct()}
    # Open notes of the types that count in Agents live (Blocker by default; a workspace picks others).
    from .feedback_types import keys_with, type_map
    live_keys = {w: keys_with(db, w, "counts_in_live", type_map(db, w)) for w in ws_ids}
    ws_of_issue = {iid: repos[rid].workspace_id for iid, rid, _t, _s in issues}
    blockers: dict = {}
    for iid, sev, n in (db.query(FeedbackItem.issue_id, FeedbackItem.severity, func.count(FeedbackItem.id))
                        .filter(FeedbackItem.issue_id.in_(ids), FeedbackItem.status.notin_(RESOLVED_STATUSES))
                        .group_by(FeedbackItem.issue_id, FeedbackItem.severity).all()):
        if sev in live_keys.get(ws_of_issue.get(iid), ()):
            blockers[iid] = blockers.get(iid, 0) + int(n)
    counts: dict = {}
    for iid, rid, tid, st in issues:
        repo = repos[rid]
        wd = ws_default.get(repo.workspace_id)
        t = tid if tid in tracks else repo.default_track_id if repo.default_track_id in tracks else (wd.id if wd else None)
        if t is None:
            continue
        counts[t] = _add(counts.get(t, ZERO), {"open": 1, "in_round": int(iid in in_round),
                                                "waiting_on_people": int(st in ("dev_done", "waiting")),
                                                "open_blockers": int(blockers.get(iid, 0))})

    def ref(t):
        return {"id": str(t.id), "key": t.key, "label": t.label}

    order = lambda t: (t.sort or 0, t.label.lower())   # noqa: E731
    rows = []
    for top in sorted((t for t in tracks.values() if t.parent_track_id not in tracks), key=order):
        kids = [{"track": ref(k), **counts[k.id]} for k in sorted(
            (t for t in tracks.values() if t.parent_track_id == top.id), key=order) if k.id in counts]
        total = counts.get(top.id, ZERO)
        for k in kids:
            total = _add(total, {x: k[x] for x in ZERO})
        if total["open"]:
            rows.append({"track": ref(top), **total, "children": kids})
    return rows


def digest_line(rows: list[dict]) -> str | None:
    """'By track: Mobile 5 open (Android 3, iOS 2), 1 blocker open · Backend 4 open'."""
    parts = []
    for r in rows:
        s = f"{r['track']['label']} {r['open']} open"
        if r["children"]:
            s += " (" + ", ".join(f"{c['track']['label']} {c['open']}" for c in r["children"]) + ")"
        if r["open_blockers"]:
            s += f", {r['open_blockers']} blocker{'s' if r['open_blockers'] != 1 else ''} open"
        parts.append(s)
    return "By track: " + " · ".join(parts) if parts else None
