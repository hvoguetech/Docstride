"""Feedback items (docs/agent-loop-plan.md, step 5).

A review remark as data — about a build, an acceptance criterion, a place in the code or the issue in
general; blocker / should / nit; open → addressed or won't fix (or needs more, when a person reopens it);
tagged with the round it was given in and the round, actor and commit / PR / build that resolved it.

* ``add`` — a person (the Feedback card, a send-back) or a reviewing agent gives feedback.
* ``address`` — whoever does the work marks it addressed (with what resolved it) or won't fix with a reason.
  Agents can't drop a blocker; only a person can.
* ``update`` — a person changes severity or status (reopen → needs_more).
* ``from_comment`` — the old ``mark_feedback_addressed`` on a comment keeps working: the comment becomes an
  addressed item.
* ``summary`` / ``gate_item`` — "3 of 4 addressed · 1 blocker open"; an open note of a type that blocks
  closing keeps the issue from done.

What a note does is decided by its **type** (``services/feedback_types.py``: Blocker, Should, Nit, and any a
workspace adds) — ``severity`` stores the type's key: whether it sends the work back (``maybe_send_back``),
blocks closing (``gate_item``), can only be dropped by a person (``address``) and counts in Agents live.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..core.actors import is_agent_account
from ..models.feedback import FEEDBACK_STATUSES, RESOLVED_STATUSES, FeedbackItem
from . import feedback_types

STATUS_LABEL = {"open": "open", "addressed": "addressed", "wont_fix": "won't fix", "needs_more": "needs more"}


def _iso(dt) -> Optional[str]:
    return dt.isoformat() if dt else None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _uuid(v, what: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(v))
    except (ValueError, TypeError):
        raise HTTPException(status_code=422, detail=f"Not a valid {what}: {v}")


def _ref(u) -> Optional[dict]:
    if u is None:
        return None
    return {"id": str(u.id), "username": u.username, "type": "agent" if is_agent_account(u) else "human"}


def _short(s: Optional[str], n: int = 80) -> str:
    s = " ".join((s or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


def get(db: Session, issue, item_id: str) -> FeedbackItem:
    it = db.get(FeedbackItem, _uuid(item_id, "feedback item id"))
    if it is None or it.issue_id != issue.id:
        raise HTTPException(status_code=404, detail="Feedback item not found on this issue")
    return it


def _about(db: Session, issue, *, artifact_id: Optional[str] = None, ac: Optional[str] = None,
           file: Optional[str] = None, line: Optional[int] = None) -> dict:
    """Resolve what the remark is about: a build on this issue, one of its ACs, a file (+ line), or general."""
    if artifact_id:
        from ..models.artifact import Artifact
        a = db.get(Artifact, _uuid(artifact_id, "artifact id"))
        if a is None or a.owner_type != "issue" or a.owner_id != issue.id:
            raise HTTPException(status_code=422, detail=f"#{issue.number} has no build {artifact_id}")
        return {"kind": "artifact", "artifact_id": str(a.id)}
    if ac:
        from .checks import _find_ac
        crit = _find_ac(db, issue, ac)
        return {"kind": "ac", "ac_id": str(crit.id), "ac_ref": crit.ref}
    if file:
        f = file.strip()[:500]
        if not f:
            raise HTTPException(status_code=422, detail="file is empty")
        out = {"kind": "file", "file": f}
        if line:
            if line < 1:
                raise HTTPException(status_code=422, detail="line must be 1 or more")
            out["line"] = int(line)
        return out
    return {"kind": "general"}


def about_text(db: Session, about: Optional[dict]) -> str:
    """'APK build #14' · 'AC-1' · 'src/auth/google.ts:42' · 'general'."""
    about = about or {}
    k = about.get("kind")
    if k == "artifact" and about.get("artifact_id"):
        from ..models.artifact import Artifact
        from .builds import build_text
        try:
            a = db.get(Artifact, uuid.UUID(str(about["artifact_id"])))
        except (ValueError, TypeError):
            a = None
        return build_text(a) if a is not None else "a build"
    if k == "ac":
        return about.get("ac_ref") or "a criterion"
    if k == "file":
        return f"{about['file']}:{about['line']}" if about.get("line") else about.get("file") or "a file"
    return "general"


def _round_of(db: Session, issue):
    from . import rounds
    return rounds.current_round(db, issue) or rounds.latest_round(db, issue)


def _tmap(db: Session, issue) -> dict:
    """The issue's workspace's feedback types by key."""
    return feedback_types.type_map(db, feedback_types.workspace_id_of(db, issue))


def _tmap_of_item(db: Session, it: FeedbackItem) -> dict:
    from ..models.issue import Issue
    issue = db.get(Issue, it.issue_id)
    return _tmap(db, issue) if issue is not None else feedback_types.type_map(db, None)


def item_dict(db: Session, it: FeedbackItem, tmap: Optional[dict] = None) -> dict:
    rb = it.resolved_by or {}
    t = feedback_types.type_for(db, None, it.severity, tmap if tmap is not None else _tmap_of_item(db, it))
    return {"id": str(it.id), "body": it.body, "severity": it.severity,
            "type": {"key": t.key, "label": t.label, "color": t.color, "sends_back": t.sends_back,
                     "blocks_closing": t.blocks_closing, "person_only_drop": t.person_only_drop},
            "status": it.status,
            "status_label": STATUS_LABEL.get(it.status, it.status), "resolved": it.status in RESOLVED_STATUSES,
            "about": {**(it.about or {"kind": "general"}), "text": about_text(db, it.about)},
            "author": _ref(it.author), "round": it.round.number if it.round is not None else None,
            "addressed_in_round": it.addressed_in_round.number if it.addressed_in_round is not None else None,
            "addressed_by": _ref(it.addressed_by), "addressed_at": _iso(it.addressed_at),
            "resolved_by": {k: rb.get(k) for k in ("commit", "pr", "artifact_id", "note") if rb.get(k)} or None,
            "comment_id": str(it.comment_id) if it.comment_id else None,
            "created_at": _iso(it.created_at), "updated_at": _iso(it.updated_at)}


def items_of(db: Session, issue, tmap: Optional[dict] = None) -> list[FeedbackItem]:
    """Open first (the types listed first on top — blockers by default), then resolved; newest first within each."""
    tmap = _tmap(db, issue) if tmap is None else tmap
    rows = db.query(FeedbackItem).filter(FeedbackItem.issue_id == issue.id).all()
    return sorted(rows, key=lambda r: (r.status in RESOLVED_STATUSES, tmap[r.severity].position if r.severity in tmap else 99,
                                       -(r.created_at.timestamp() if r.created_at else 0)))


def summary(db: Session, issue, rows: Optional[list] = None, tmap: Optional[dict] = None) -> dict:
    tmap = _tmap(db, issue) if tmap is None else tmap
    rows = items_of(db, issue, tmap) if rows is None else rows
    total = len(rows)
    resolved = sum(1 for r in rows if r.status in RESOLVED_STATUSES)
    blocking = feedback_types.keys_with(db, None, "blocks_closing", tmap)
    blockers = sum(1 for r in rows if r.severity in blocking and r.status not in RESOLVED_STATUSES)
    parts = [f"{resolved} of {total} addressed"] if total else []
    if blockers:
        parts.append(f"{blockers} blocker{'s' if blockers != 1 else ''} open")
    return {"total": total, "addressed": resolved, "open": total - resolved, "blockers_open": blockers,
            "text": " · ".join(parts) or "No feedback yet"}


def can_send_back(db: Session, issue) -> bool:
    """Would a person's note of a sending-back type send the work back right now? Only while the round waits
    for a person's review (the same test as the Send back button)."""
    from . import rounds
    h = rounds.open_handoff(db, rounds.current_round(db, issue))
    return issue.status == "dev_done" or (h is not None and h.status == "pending" and h.to_kind == "person")


def list_view(db: Session, issue) -> dict:
    tmap = _tmap(db, issue)
    rows = items_of(db, issue, tmap)
    active = sorted((t for t in tmap.values() if not t.hidden), key=lambda t: (t.position, t.key))
    return {"issue_number": issue.number, "items": [item_dict(db, r, tmap) for r in rows],
            "summary": summary(db, issue, rows, tmap), "about_options": about_options(db, issue),
            # The workspace's types the Add feedback form offers, and whether a sending-back note would send the
            # work back right now (the form's button reads "Add & send back" then).
            "types": [feedback_types.type_dict(t) for t in active], "can_send_back": can_send_back(db, issue)}


def about_options(db: Session, issue) -> dict:
    """What a person can point a remark at in the Feedback card: the issue's builds and its ACs."""
    from . import builds
    from .checks import _issue_acs
    out_builds = []
    for a in builds.builds_of(db, issue):
        if a.status != "ready":
            continue
        out_builds.append({"id": str(a.id), "text": about_text(db, {"kind": "artifact", "artifact_id": str(a.id)})})
    acs = [{"id": str(c.id), "ref": c.ref, "text": _short(c.description, 60)} for c in _issue_acs(db, issue)]
    return {"builds": out_builds, "criteria": acs}


def _log(db: Session, event: str, issue, actor, it: FeedbackItem, comment: str) -> None:
    from . import activity_log
    activity_log.record_event(db, event, issue=issue, actor=actor.username if actor else None,
                              actor_id=actor.id if actor else None, new_value=it.severity, comment=comment)


def add(db: Session, issue, actor, *, body: str, severity: str = "should", artifact_id: Optional[str] = None,
        ac: Optional[str] = None, file: Optional[str] = None, line: Optional[int] = None,
        comment_id=None, allow_hidden: bool = False) -> FeedbackItem:
    """``severity`` is a type key of the issue's workspace (blocker / should / nit, or one it added). A hidden
    type is refused unless ``allow_hidden`` (the Send back button files its reason as a blocker whatever the
    workspace shows)."""
    body = (body or "").strip()
    if not body:
        raise HTTPException(status_code=422, detail="Say what should change")
    severity = (severity or "should").strip().lower()
    tmap = _tmap(db, issue)
    t = tmap.get(severity)
    if t is None or (t.hidden and not allow_hidden):
        raise HTTPException(status_code=422, detail="severity must be one of "
                            + ", ".join(x.key for x in sorted(tmap.values(), key=lambda x: (x.position, x.key)) if not x.hidden))
    rnd = _round_of(db, issue)
    it = FeedbackItem(issue_id=issue.id, round_id=rnd.id if rnd is not None else None, author_id=actor.id if actor else None,
                      about=_about(db, issue, artifact_id=artifact_id, ac=ac, file=file, line=line),
                      body=body[:8000], severity=severity, status="open", comment_id=comment_id)
    db.add(it)
    db.flush()
    _log(db, "feedback_added", issue, actor, it, f"{severity}: {_short(body)}")
    return it


def maybe_send_back(db: Session, repository, issue, actor, it: FeedbackItem) -> Optional[int]:
    """A person's note of a type that sends back, added while the round waits for review, sends the work back:
    the round closes as sent back and the next one opens with the note as its goal, the work going to whoever
    implemented last — exactly what the Send back button does, with the note as the reason. Anything else (an
    agent's note, a type that doesn't send back, a round that is still being worked) leaves the note saved: it
    simply joins the round that is running. Returns the new round's number, or None."""
    if actor is None or is_agent_account(actor):
        return None
    t = feedback_types.type_for(db, feedback_types.workspace_id_of(db, issue), it.severity)
    if not t.sends_back or not can_send_back(db, issue):
        return None
    from . import issue_next, rounds
    issue_next.send_back(db, repository, issue, actor, it.body, item=it, trigger="feedback")
    rnd = rounds.current_round(db, issue)
    return rnd.number if rnd is not None else None


def address(db: Session, issue, actor, item_id: str, *, status: str = "addressed", commit: Optional[str] = None,
            pr: Optional[int] = None, artifact_id: Optional[str] = None, note: Optional[str] = None) -> FeedbackItem:
    """Mark an item addressed (with what resolved it) or won't fix (say why). Agents can't drop a blocker."""
    it = get(db, issue, item_id)
    status = (status or "addressed").strip().lower()
    if status not in RESOLVED_STATUSES:
        raise HTTPException(status_code=422, detail="status must be addressed or wont_fix")
    note = (note or "").strip() or None
    if status == "wont_fix":
        if not note and is_agent_account(actor):
            raise HTTPException(status_code=422, detail="Say why it won't be fixed")
        if is_agent_account(actor):
            t = feedback_types.type_for(db, feedback_types.workspace_id_of(db, issue), it.severity)
            if t.person_only_drop:
                raise HTTPException(status_code=403,
                                    detail=f"Only a person can drop a {t.label.lower()} — ask the accountable person")
    resolved = {}
    if commit:
        resolved["commit"] = str(commit).strip()[:80]
    if pr:
        resolved["pr"] = int(pr)
    if artifact_id:
        resolved["artifact_id"] = _about(db, issue, artifact_id=artifact_id)["artifact_id"]
    if note:
        resolved["note"] = note[:2000]
    rnd = _round_of(db, issue)
    it.status, it.resolved_by = status, resolved or None
    it.addressed_by_id, it.addressed_at = actor.id, _now()
    it.addressed_in_round_id = rnd.id if rnd is not None else None
    db.flush()
    _log(db, "feedback_addressed", issue, actor, it,
         f"{STATUS_LABEL[status]}: {_short(it.body)}" + (f" — {_short(note, 120)}" if note else ""))
    return it


def update(db: Session, issue, actor, item_id: str, *, severity: Optional[str] = None, status: Optional[str] = None,
           note: Optional[str] = None) -> FeedbackItem:
    """A person changes how much it matters, or where it stands (reopening an addressed item → needs_more)."""
    from ..core.actors import require_human
    require_human(actor, "Only a person can change feedback's severity or reopen it")
    it = get(db, issue, item_id)
    if severity is not None:
        severity = severity.strip().lower()
        tmap = _tmap(db, issue)
        t = tmap.get(severity)
        if t is None or (t.hidden and severity != it.severity):   # a note may keep a type that was hidden since
            raise HTTPException(status_code=422, detail="severity must be one of "
                                + ", ".join(x.key for x in sorted(tmap.values(), key=lambda x: (x.position, x.key)) if not x.hidden))
        it.severity = severity          # changing a note's type never sends anything back
    if status is not None:
        status = status.strip().lower()
        if status not in FEEDBACK_STATUSES:
            raise HTTPException(status_code=422, detail=f"status must be one of {', '.join(FEEDBACK_STATUSES)}")
        if status in RESOLVED_STATUSES:
            return address(db, issue, actor, item_id, status=status, note=note) if it.status != status else it
        if status == "open" and it.status in RESOLVED_STATUSES:
            status = "needs_more"   # reopening says it wasn't enough
        it.status = status
        if note and note.strip():
            it.resolved_by = {**(it.resolved_by or {}), "reopen_note": note.strip()[:2000]}
    db.flush()
    _log(db, "feedback_updated", issue, actor, it, f"{STATUS_LABEL.get(it.status, it.status)}, {it.severity}: {_short(it.body)}")
    return it


def from_comment(db: Session, issue, comment, actor, note: Optional[str] = None) -> FeedbackItem:
    """``mark_feedback_addressed`` on a comment: its item (made now if there isn't one) is addressed."""
    it = db.query(FeedbackItem).filter(FeedbackItem.issue_id == issue.id, FeedbackItem.comment_id == comment.id).first()
    if it is None:
        rnd = _round_of(db, issue)
        it = FeedbackItem(issue_id=issue.id, round_id=comment.round_id or (rnd.id if rnd is not None else None),
                          author_id=comment.author_id, about={"kind": "general"}, body=(comment.body or "")[:8000] or "(empty)",
                          severity="should", status="open", comment_id=comment.id)
        db.add(it)
        db.flush()
    if it.status in RESOLVED_STATUSES:
        return it
    return address(db, issue, actor, str(it.id), status="addressed", note=note)


def address_from_answer(db: Session, issue, question, actor, answer: str) -> Optional[FeedbackItem]:
    """An agent answering the question a feedback item was asked as (a send-back) addresses the item."""
    if actor is None or not is_agent_account(actor):
        return None
    it = (db.query(FeedbackItem).filter(FeedbackItem.issue_id == issue.id, FeedbackItem.comment_id == question.id)
          .first())
    if it is None or it.status in RESOLVED_STATUSES:
        return None
    return address(db, issue, actor, str(it.id), status="addressed", note=answer)


def open_for_agent(db: Session, issue) -> list[dict]:
    """What get_feedback hands an agent: the items still to deal with (open or needs more)."""
    return [item_dict(db, r) for r in items_of(db, issue) if r.status not in RESOLVED_STATUSES]


def types_for_agent(db: Session, issue) -> list[dict]:
    """The types an agent can give (the workspace's visible ones) and what each does — so it picks a key that
    behaves as it means: a note that blocks closing keeps the issue from done; one that sends back only does
    so when a person gives it."""
    return [{"key": t["key"], "label": t["label"], "blocks_closing": t["blocks_closing"],
             "person_only_drop": t["person_only_drop"], "sends_back": t["sends_back"]}
            for t in list_view(db, issue)["types"]]


def gate_item(db: Session, issue) -> Optional[dict]:
    """'No open blocker feedback' — shown once the issue has had a note of a type that blocks closing (Blocker,
    and any type the workspace set to block)."""
    blocking = feedback_types.keys_with(db, feedback_types.workspace_id_of(db, issue), "blocks_closing")
    blockers = (db.query(FeedbackItem).filter(FeedbackItem.issue_id == issue.id, FeedbackItem.severity.in_(list(blocking)))
                .order_by(FeedbackItem.created_at).all())
    if not blockers:
        return None
    open_b = [b for b in blockers if b.status not in RESOLVED_STATUSES]
    if open_b:
        detail = (f"{len(open_b)} open: “{_short(open_b[0].body, 70)}”" + (f" and {len(open_b) - 1} more" if len(open_b) > 1 else ""))
    else:
        detail = f"All {len(blockers)} addressed" if len(blockers) > 1 else "Addressed"
    return {"key": "feedback_blockers", "label": "No open blocker feedback", "ok": not open_b, "resolves": "agent",
            "detail": detail, "count": len(open_b)}
