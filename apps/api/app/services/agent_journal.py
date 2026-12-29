"""Agent work journal on an issue (docs/agent-work-journal-plan.md): plan, progress, feedback,
questions and bulk subtasks. Shared by the API routes (api/agent_journal.py).

Every journal event is also queued for the workspace's progress sinks (services/progress_sinks.py)
— after commit, off the request path.
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..core.actors import acts_as_agent, require_human
from ..models.issue import Comment, Issue, IssueState
from ..models.issue_plan import PLAN_STEP_STATUSES, IssuePlanStep
from . import activity_log

PLAN_MAX_STEPS = 50
SUBTASKS_MAX = 50


def norm_title(t: str) -> str:
    return re.sub(r"\s+", " ", (t or "").strip().lower())


def _iso(dt) -> Optional[str]:
    return dt.isoformat() if dt else None


def _user_ref(db: Session, user_id) -> Optional[dict]:
    if not user_id:
        return None
    from ..models.user import User
    u = db.query(User).filter(User.id == user_id).first()
    return {"username": u.username, "type": getattr(u, "user_type", "human")} if u else None


def queue_event(db: Session, event: str, issue: Issue, actor, data: dict) -> None:
    """Hand a journal event to the progress sinks (sent after commit)."""
    from . import progress_sinks
    progress_sinks.queue(db, event, issue, actor, data)


# ── A. plan ────────────────────────────────────────────────────────────────────


def ensure_may_write_plan(issue: Issue, user, action: str = "writing its plan") -> None:
    """Agents may plan — and report progress on — only work they hold (claim lock) or are assigned
    to; people with repo access (already checked by the route) may always. Keeps an issue's status
    line to the agents actually doing it when several agents share a repo (agent-readiness M5)."""
    if not acts_as_agent(user):
        return
    holds = bool(issue.is_locked and issue.locked_by_id == user.id)
    assigned = any(a.id == user.id for a in (issue.assignees or []))
    if not (holds or assigned):
        holder = issue.locked_by.username if issue.is_locked and issue.locked_by else None
        raise HTTPException(status_code=403, detail=(
            f"Claim issue #{issue.number} (or be assigned to it) before {action}"
            + (f" — it's claimed by {holder}; report on your own subtask instead" if holder else "")))


def _steps(db: Session, issue: Issue) -> list[IssuePlanStep]:
    return (db.query(IssuePlanStep).filter(IssuePlanStep.issue_id == issue.id)
            .order_by(IssuePlanStep.position).all())


def plan_rollup(steps) -> dict:
    counts = {s: 0 for s in PLAN_STEP_STATUSES}
    for st in steps:
        counts[st.status] = counts.get(st.status, 0) + 1
    return {"total": len(steps), "done": counts["done"], "doing": counts["doing"],
            "skipped": counts["skipped"], "pending": counts["pending"]}


def snapshot_plan(db: Session, issue: Issue, rnd) -> None:
    """A round is ending: keep the plan as it stands on the round (step 4). An issue with no plan stores
    nothing. Called from ``rounds._close``, the one place every round ends (sent back, check failed,
    superseded, accepted)."""
    steps = _steps(db, issue)
    if not steps:
        rnd.plan_snapshot = None
        return
    roll = plan_rollup(steps)
    rnd.plan_snapshot = {
        "steps": [{"id": str(s.id), "title": s.title, "detail": s.detail, "status": s.status} for s in steps],
        "done": roll["done"], "total": roll["total"], "skipped": roll["skipped"],
        "version": issue.plan_version or 0,
    }


def carry_over_plan(db: Session, issue: Issue, rnd) -> None:
    """The next round opened: it starts with only the steps that were not finished (step 4). Finished and
    skipped steps leave the live plan — the closed round's snapshot has them. Pending steps stay; a step that
    was "doing" goes back to pending, since nobody is doing it yet. Carried steps are tagged with the new
    round. The plan version moves on, so an agent holding the old copy gets the "the plan changed meanwhile"
    409 rather than overwriting this round's plan. An issue with no plan is left alone."""
    steps = _steps(db, issue)
    if not steps:
        return
    left = []
    for st in steps:
        if st.status in ("done", "skipped"):
            db.delete(st)
        else:
            if st.status == "doing":
                st.status = "pending"
            left.append(st)
    for i, st in enumerate(left):
        st.position = i
        st.round_id = rnd.id
    issue.plan_version = (issue.plan_version or 0) + 1
    issue.plan_updated_at = func.now()
    db.flush()


def _earlier_rounds(db: Session, issue: Issue, shown_id) -> list[dict]:
    """Rounds that ended with a plan, newest first, each with its steps and counts (read-only)."""
    from ..models.round import IssueRound
    rows = (db.query(IssueRound).filter(IssueRound.issue_id == issue.id, IssueRound.plan_snapshot.isnot(None))
            .order_by(IssueRound.number.desc()).all())
    out = []
    for r in rows:
        if shown_id is not None and r.id == shown_id:
            continue
        snap = r.plan_snapshot or {}
        out.append({"id": str(r.id), "number": r.number, "outcome": r.outcome, "trigger": r.trigger,
                    "closed_at": _iso(r.closed_at),
                    "done": snap.get("done", 0), "total": snap.get("total", len(snap.get("steps") or [])),
                    "skipped": snap.get("skipped", 0),
                    "steps": [{"id": x.get("id"), "position": i + 1, "title": x.get("title"), "detail": x.get("detail"),
                               "status": x.get("status")} for i, x in enumerate(snap.get("steps") or [])]})
    return out


def plan_view(db: Session, issue: Issue) -> dict:
    from . import rounds
    steps = _steps(db, issue)
    closed_issue = getattr(issue.state, "value", issue.state) == "closed"
    rnd = rounds.current_round(db, issue) or (rounds.latest_round(db, issue) if closed_issue else None)
    return {
        "issue_number": issue.number,
        "version": issue.plan_version or 0,
        "updated_at": _iso(issue.plan_updated_at),
        "updated_by": _user_ref(db, issue.plan_updated_by_id),
        "written_by": _user_ref(db, issue.plan_written_by_id or issue.plan_updated_by_id),
        # The steps are the current round's plan (step 4); earlier rounds' final plans are read-only below.
        "round": ({"id": str(rnd.id), "number": rnd.number, "trigger": rnd.trigger, "goal": rnd.goal}
                  if rnd is not None else None),
        "steps": [{"id": str(s.id), "position": i + 1, "title": s.title, "text": s.title, "detail": s.detail,
                   "status": s.status, "updated_at": _iso(s.updated_at)} for i, s in enumerate(steps)],
        "rollup": plan_rollup(steps),
        "earlier_rounds": _earlier_rounds(db, issue, rnd.id if rnd is not None else None),
    }


def set_plan(db: Session, issue: Issue, steps: list[dict], user, expected_version: Optional[int] = None) -> dict:
    ensure_may_write_plan(issue, user)
    if expected_version is not None and expected_version != (issue.plan_version or 0):
        raise HTTPException(status_code=409,
                            detail=f"The plan changed meanwhile (now version {issue.plan_version}); re-read it and retry")
    if len(steps) > PLAN_MAX_STEPS:
        raise HTTPException(status_code=422, detail=f"A plan can have at most {PLAN_MAX_STEPS} steps")
    existing = _steps(db, issue)
    by_title = {}
    for st in existing:
        by_title.setdefault(norm_title(st.title), st)
    keep = set()
    for i, raw in enumerate(steps):
        title = (raw.get("title") or "").strip()
        if not title:
            raise HTTPException(status_code=422, detail=f"Step {i + 1} needs a title")
        new_status = raw.get("status")
        if new_status is not None and new_status not in PLAN_STEP_STATUSES:
            raise HTTPException(status_code=422, detail=f"status must be one of {', '.join(PLAN_STEP_STATUSES)}")
        st = by_title.pop(norm_title(title), None)
        if st is None:
            st = IssuePlanStep(issue_id=issue.id, title=title[:300], status=new_status or "pending")
            db.add(st)
        else:
            st.title = title[:300]
            if new_status:
                st.status = new_status
        st.position = i
        st.detail = raw.get("detail") if raw.get("detail") is not None else st.detail
        st.updated_by_id = user.id
        keep.add(id(st))
    for st in existing:
        if id(st) not in keep:
            db.delete(st)
    old_total = len(existing)
    previous_author = issue.plan_written_by_id
    issue.plan_version = (issue.plan_version or 0) + 1
    issue.plan_updated_at = func.now()
    issue.plan_updated_by_id = user.id
    issue.plan_written_by_id = user.id
    db.flush()
    prev = _user_ref(db, previous_author) if previous_author and previous_author != user.id else None
    activity_log.record_event(db, "plan_updated", issue=issue, actor=user.username, actor_id=user.id,
                              old_value=f"{old_total} steps", new_value=f"{len(steps)} steps",
                              comment=(f"Plan v{issue.plan_version}" +
                                       (f" (revised {prev['username']}'s plan)" if prev else "")))
    view = plan_view(db, issue)
    queue_event(db, "plan_updated", issue, user, {"plan": view["rollup"], "version": issue.plan_version,
                                                  "steps": [{"title": s["title"], "status": s["status"]} for s in view["steps"]]})
    db.commit()
    return plan_view(db, issue)


def resolve_step(db: Session, issue: Issue, ref) -> IssuePlanStep:
    steps = _steps(db, issue)
    ref_s = str(ref).strip()
    if ref_s.isdigit() and 1 <= int(ref_s) <= len(steps):
        return steps[int(ref_s) - 1]
    for st in steps:
        if str(st.id) == ref_s:
            return st
    for st in steps:
        if norm_title(st.title) == norm_title(ref_s):
            return st
    raise HTTPException(status_code=404, detail=f"No plan step '{ref}' on issue #{issue.number}")


def update_step(db: Session, issue: Issue, ref, fields: dict, user) -> dict:
    ensure_may_write_plan(issue, user)
    st = resolve_step(db, issue, ref)
    old = st.status
    if fields.get("status") is not None:
        if fields["status"] not in PLAN_STEP_STATUSES:
            raise HTTPException(status_code=422, detail=f"status must be one of {', '.join(PLAN_STEP_STATUSES)}")
        st.status = fields["status"]
    if fields.get("title"):
        st.title = fields["title"][:300]
    if fields.get("detail") is not None:
        st.detail = fields["detail"]
    st.updated_by_id = user.id
    issue.plan_updated_at = func.now()
    issue.plan_updated_by_id = user.id
    db.flush()
    activity_log.record_event(db, "plan_step_updated", issue=issue, actor=user.username, actor_id=user.id,
                              old_value=old, new_value=st.status, comment=st.title)
    steps = _steps(db, issue)
    pos = next((i + 1 for i, s in enumerate(steps) if s.id == st.id), None)
    queue_event(db, "plan_step_updated", issue, user, {
        "step": {"position": pos, "title": st.title, "status": st.status, "previous_status": old},
        "plan": plan_rollup(steps)})
    db.commit()
    return plan_view(db, issue)


# ── B. progress ────────────────────────────────────────────────────────────────


def post_progress(db: Session, issue: Issue, user, *, summary: str, step=None, percent=None,
                  run_id: Optional[str] = None, client_key: Optional[str] = None) -> Comment:
    summary = (summary or "").strip()
    if not summary:
        raise HTTPException(status_code=422, detail="summary is required")
    ensure_may_write_plan(issue, user, "posting progress on it")
    if client_key:
        dup = (db.query(Comment)
               .filter(Comment.issue_id == issue.id, Comment.kind == "progress",
                       Comment.meta["client_key"].astext == client_key).first())
        if dup is not None:
            return dup
    meta: dict = {}
    st = None
    if step not in (None, ""):
        st = resolve_step(db, issue, step)
        meta["step_id"] = str(st.id)
        if st.status == "pending":
            st.status = "doing"
            st.updated_by_id = user.id
    if percent is not None:
        try:
            meta["percent"] = max(0, min(100, int(percent)))
        except (TypeError, ValueError):
            raise HTTPException(status_code=422, detail="percent must be a number 0–100")
    if run_id:
        meta["run_id"] = str(run_id)
        try:
            from ..models.agent_trace import AgentRun
            from . import run_lifecycle
            run = db.query(AgentRun).filter(AgentRun.id == run_id).first()
            if run is not None:
                run_lifecycle.touch_run(db, run)
        except Exception:  # heartbeat is best-effort
            pass
    if client_key:
        meta["client_key"] = client_key
    c = Comment(issue_id=issue.id, author_id=user.id, body=summary[:8000], kind="progress", meta=meta or None)
    db.add(c)
    db.flush()
    steps = _steps(db, issue)
    pos = next((i + 1 for i, s in enumerate(steps) if st is not None and s.id == st.id), None)
    queue_event(db, "progress", issue, user, {
        "summary": c.body, "percent": meta.get("percent"),
        "step": {"position": pos, "title": st.title, "status": st.status} if st is not None else None,
        "plan": plan_rollup(steps) if steps else None})
    db.commit()
    db.refresh(c)
    return c


def agent_activity(db: Session, issue: Issue) -> Optional[dict]:
    """The latest progress update: who, which step, when, and the state of their run."""
    c = (db.query(Comment).filter(Comment.issue_id == issue.id, Comment.kind == "progress")
         .order_by(Comment.created_at.desc()).first())
    if c is None:
        return None
    meta = c.meta or {}
    step = None
    if meta.get("step_id"):
        steps = _steps(db, issue)
        for i, s in enumerate(steps):
            if str(s.id) == meta["step_id"]:
                step = {"position": i + 1, "total": len(steps), "title": s.title, "status": s.status}
    run_status = None
    try:
        from ..models.agent_trace import AgentRun
        q = db.query(AgentRun.status).filter(AgentRun.agent_user_id == c.author_id)
        run = (q.filter(AgentRun.id == meta["run_id"]).first() if meta.get("run_id")
               else q.filter(AgentRun.issue_id == issue.id).order_by(AgentRun.started_at.desc()).first())
        run_status = run[0] if run else None
    except Exception:
        pass
    return {"actor": _user_ref(db, c.author_id), "summary": c.body, "percent": meta.get("percent"),
            "step": step, "updated_at": _iso(c.created_at), "run_status": run_status}


# ── C. feedback + questions ─────────────────────────────────────────────────────


def _cursor(db: Session, issue: Issue, user):
    from ..models.issue_view import IssueView
    return db.query(IssueView).filter(IssueView.issue_id == issue.id, IssueView.user_id == user.id).first()


def _comment_dict(db: Session, c: Comment) -> dict:
    return {"id": str(c.id), "kind": c.kind, "body": c.body, "author": _user_ref(db, c.author_id),
            "created_at": _iso(c.created_at), "meta": c.meta or {},
            "addressed_at": _iso(c.addressed_at), "addressed_by": _user_ref(db, c.addressed_by_id)}


QUESTION_STATUSES = ("open", "answered", "needs_more", "resolved")


def q_direction(meta: Optional[dict]) -> str:
    """to_person (an agent asks a person — the original kind) | to_agent (a person asks the agent)."""
    return (meta or {}).get("direction") or "to_person"


def q_status(meta: Optional[dict]) -> str:
    m = meta or {}
    if m.get("status") in QUESTION_STATUSES:
        return m["status"]
    return "resolved" if m.get("answered_by_comment_id") else "open"   # questions from before part G


def get_feedback(db: Session, issue: Issue, user, *, peek: bool = False) -> dict:
    """What the caller hasn't seen yet: others' comments, questions, answers and follow-ups (incl.
    plan-step comments) and review decisions on the issue's linked specs, oldest first. Moves the
    caller's cursor unless peek. Always lists the questions people asked the agent that still need an
    answer (``questions_for_you``)."""
    from ..models.document import DocumentReview
    from ..models.issue_view import IssueView
    from ..models.reference import issue_document_table
    view = _cursor(db, issue, user)
    since = view.last_viewed_at if view is not None else None
    q = (db.query(Comment).filter(Comment.issue_id == issue.id, Comment.author_id != user.id,
                                  Comment.kind.in_(("comment", "answer", "question", "followup"))))
    if since is not None:
        q = q.filter(Comment.created_at > since)
    rows = q.order_by(Comment.created_at).all()
    newest = max((c.created_at for c in rows), default=None)
    items = [{"type": "comment", **_comment_dict(db, c)} for c in rows]
    doc_ids = [r.document_id for r in db.execute(
        issue_document_table.select().where(issue_document_table.c.issue_id == issue.id)).fetchall()]
    if doc_ids:
        rq = db.query(DocumentReview).filter(DocumentReview.document_id.in_(doc_ids),
                                             DocumentReview.reviewer_id != user.id)
        if since is not None:
            rq = rq.filter(DocumentReview.created_at > since)
        for r in rq.order_by(DocumentReview.created_at).all():
            st = r.status.value if hasattr(r.status, "value") else str(r.status)
            if st == "pending":
                continue
            if newest is None or r.created_at > newest:
                newest = r.created_at
            items.append({"type": "review", "id": str(r.id), "document_id": str(r.document_id),
                          "status": st, "body": r.body, "author": _user_ref(db, r.reviewer_id),
                          "created_at": _iso(r.created_at)})
    # New file versions and deprecations by others (part I). New files are left out — they're in the
    # issue's file list; what matters here is that an input the agent may already have read changed.
    from . import issue_files
    for ch in issue_files.files_changed_since(db, issue, since, issue.repository.owner.username,
                                              issue.repository.name)[0]:
        if ch["change"] == "new_file":
            continue
        by = (ch.get("uploader") or {}).get("username") if ch["change"] == "new_version" \
            else (ch.get("deprecated_by") or {}).get("username") if ch["change"] == "deprecated" else None
        if by == user.username:
            continue
        at = datetime.fromisoformat(ch["at"]) if ch.get("at") else None
        if at is not None and (newest is None or at > newest):
            newest = at
        items.append({"type": "file", "change": ch["change"], "created_at": ch["at"], "file": {
            k: ch.get(k) for k in ("id", "asset_id", "name", "version", "status", "note", "deprecated_reason")}})
    items.sort(key=lambda x: x.get("created_at") or "")
    # The read position moves to the newest item returned (not "now"), so nothing written around the
    # same moment — in another transaction or with a skewed clock — is skipped.
    if not peek and newest is not None:
        if view is None:
            db.add(IssueView(issue_id=issue.id, user_id=user.id, last_viewed_at=newest))
        elif view.last_viewed_at is None or newest > view.last_viewed_at:
            view.last_viewed_at = newest
        db.commit()
    # Feedback items (step 5): what's still to deal with, whatever the read position — address each with
    # address_feedback(item_id, …) once it's done.
    from . import feedback
    return {"issue_number": issue.number, "since": _iso(since), "items": items,
            "feedback_items": feedback.open_for_agent(db, issue), "feedback_summary": feedback.summary(db, issue),
            "feedback_types": feedback.types_for_agent(db, issue),
            "waiting_on": _open_question(db, issue),
            "questions_for_you": questions_for_agent(db, issue),
            "built_from_stale": issue_files.stale_snapshots_for(db, issue, user)}


def _questions(db: Session, issue: Issue) -> list[Comment]:
    return (db.query(Comment).filter(Comment.issue_id == issue.id, Comment.kind == "question")
            .order_by(Comment.created_at).all())


def _open_question(db: Session, issue: Issue) -> Optional[dict]:
    """The latest unanswered question an agent asked a person (the issue is waiting on it)."""
    for c in reversed(_questions(db, issue)):
        if q_direction(c.meta) == "to_person" and q_status(c.meta) == "open":
            return {"question_id": str(c.id), "question": c.body, "options": (c.meta or {}).get("options", [])}
    return None


def questions_for_agent(db: Session, issue: Issue) -> list[dict]:
    """Questions people asked the agent that still need an answer: open, or a follow-up asked for more."""
    out = []
    for c in _questions(db, issue):
        if q_direction(c.meta) == "to_agent" and q_status(c.meta) in ("open", "needs_more"):
            thread = _thread(db, issue, c)
            out.append({"question_id": str(c.id), "question": c.body, "status": q_status(c.meta),
                        "asked_by": _user_ref(db, c.author_id),
                        "follow_ups": [t["body"] for t in thread if t["kind"] == "followup"]})
    return out


def _thread(db: Session, issue: Issue, q: Comment) -> list[dict]:
    rows = (db.query(Comment).filter(Comment.issue_id == issue.id, Comment.kind.in_(("answer", "followup")),
                                     Comment.meta["question_id"].astext == str(q.id))
            .order_by(Comment.created_at).all())
    return [_comment_dict(db, r) for r in rows]


def question_view(db: Session, issue: Issue, q: Comment) -> dict:
    meta = q.meta or {}
    return {"id": str(q.id), "question": q.body, "direction": q_direction(meta), "status": q_status(meta),
            "asked_by": _user_ref(db, q.author_id), "asked_at": _iso(q.created_at),
            "options": meta.get("options", []), "allow_other": meta.get("allow_other", True),
            "notify": meta.get("notify"), "accepted_answer_id": meta.get("accepted_answer_id"),
            "resolved_by": meta.get("resolved_by"), "resolved_at": meta.get("resolved_at"),
            "thread": _thread(db, issue, q)}


def list_questions(db: Session, issue: Issue, *, status_filter: Optional[str] = None,
                   direction: Optional[str] = None) -> dict:
    all_q = [question_view(db, issue, c) for c in _questions(db, issue)]
    counts = {s: 0 for s in QUESTION_STATUSES}
    for v in all_q:
        counts[v["status"]] += 1
    counts["total"] = len(all_q)
    rows = [v for v in all_q if (not status_filter or v["status"] == status_filter)
            and (not direction or v["direction"] == direction)]
    return {"issue_number": issue.number, "counts": counts, "questions": rows}


def question_gate(db: Session, issue: Issue) -> tuple[list[dict], list[dict]]:
    """(blocking, warnings) for handing work off: questions people asked the agent that are still open
    or need more block; answered-but-not-accepted ones only warn."""
    blocking, warnings = [], []
    for c in _questions(db, issue):
        if q_direction(c.meta) != "to_agent":
            continue
        st = q_status(c.meta)
        ref = {"question_id": str(c.id), "question": c.body[:200], "status": st}
        if st in ("open", "needs_more"):
            blocking.append(ref)
        elif st == "answered":
            warnings.append(ref)
    return blocking, warnings


def mark_addressed(db: Session, issue: Issue, comment_id: str, user, note: Optional[str] = None) -> dict:
    c = db.query(Comment).filter(Comment.id == comment_id, Comment.issue_id == issue.id).first()
    if c is None:
        raise HTTPException(status_code=404, detail="Comment not found on this issue")
    c.addressed_at = func.now()
    c.addressed_by_id = user.id
    if note and note.strip():
        db.add(Comment(issue_id=issue.id, author_id=user.id, body=note.strip()[:8000], kind="comment",
                       meta={"reply_to": str(c.id)}))
    # Feedback items (step 5): the comment is (or becomes) an addressed feedback item.
    from . import feedback
    feedback.from_comment(db, issue, c, user, note=note)
    db.commit()
    db.refresh(c)
    return _comment_dict(db, c)


def _question_recipient(db: Session, repository, issue: Issue, notify: Optional[str]):
    from ..models.user import User
    if notify:
        u = db.query(User).filter(User.username == notify).first()
        if u is None:
            raise HTTPException(status_code=422, detail=f"No user '{notify}'")
        return u
    for a in issue.assignees or []:
        if getattr(a, "user_type", "human") != "agent":
            return a
    author = db.query(User).filter(User.id == issue.author_id).first()
    if author is not None and getattr(author, "user_type", "human") != "agent":
        return author
    return db.query(User).filter(User.id == repository.owner_id).first()


def ask_questions(db: Session, repository, issue: Issue, user, *, questions: list[str], to: Optional[str] = None,
                  options: Optional[list] = None, allow_other: bool = True, notify: Optional[str] = None) -> dict:
    """Ask one or many questions. ``to`` defaults by caller: an agent asks a person (``to_person``:
    the issue waits and the person is notified); a person asks the agent (``to_agent``)."""
    from ..models.mention import Mention
    texts = [t.strip()[:4000] for t in (questions or []) if t and t.strip()]
    if not texts:
        raise HTTPException(status_code=422, detail="question is required")
    if len(texts) > 25:
        raise HTTPException(status_code=422, detail="At most 25 questions at once")
    direction = {"person": "to_person", "agent": "to_agent"}.get(to or "", None) or (
        "to_person" if acts_as_agent(user) else "to_agent")
    old_status = issue.status
    created: list[Comment] = []
    recipient = None
    if direction == "to_person":
        opts = [str(o).strip()[:200] for o in (options or []) if str(o).strip()][:8]
        recipient = _question_recipient(db, repository, issue, notify)
        for t in texts:
            c = Comment(issue_id=issue.id, author_id=user.id, body=t, kind="question",
                        meta={"direction": "to_person", "status": "open", "options": opts,
                              "allow_other": bool(allow_other),
                              "notify": recipient.username if recipient else None})
            db.add(c)
            created.append(c)
        db.flush()
        from .issue_status import set_status
        set_status(db, issue, "waiting", actor=user,
                   note=f"Waiting on {recipient.username if recipient else 'a person'}: {texts[0][:120]}")
        try:
            from .run_lifecycle import pause_runs_for_issue
            pause_runs_for_issue(db, issue.id, reason=f"Waiting on {recipient.username if recipient else 'a person'}: {texts[0][:200]}")
        except Exception:
            pass
    else:
        for t in texts:
            c = Comment(issue_id=issue.id, author_id=user.id, body=t, kind="question",
                        meta={"direction": "to_agent", "status": "open"})
            db.add(c)
            created.append(c)
        db.flush()
    mention_ids = []
    if recipient is not None and recipient.id != user.id:
        for c in created:
            m = Mention(source_type="issue_comment", source_id=c.id, repository_id=repository.id,
                        workspace_id=getattr(repository, "workspace_id", None),
                        mentioned_user_id=recipient.id, author_id=user.id)
            db.add(m)
            db.flush()
            mention_ids.append(m.id)
    activity_log.record_event(db, "question_asked", issue=issue, actor=user.username, actor_id=user.id,
                              old_value=old_status, new_value=issue.status,
                              comment=(texts[0] if len(texts) == 1 else f"{len(texts)} questions")[:500])
    queue_event(db, "question", issue, user, {"direction": direction, "questions": texts,
                                              "notify": recipient.username if recipient else None})
    db.commit()
    try:
        from .mentions import notify_new_mentions
        notify_new_mentions(mention_ids)
    except Exception:
        pass
    views = [question_view(db, issue, c) for c in created]
    return {"questions": views, "question": views[0], "direction": direction, "status": issue.status,
            "notified": recipient.username if recipient else None, "old_status": old_status}


def ask_question(db: Session, repository, issue: Issue, user, *, question: str, options: list,
                 allow_other: bool = True, notify: Optional[str] = None) -> dict:
    return ask_questions(db, repository, issue, user, questions=[question], options=options,
                         allow_other=allow_other, notify=notify)


def _question_or_404(db: Session, issue: Issue, question_id: str) -> Comment:
    q = db.query(Comment).filter(Comment.id == question_id, Comment.issue_id == issue.id,
                                 Comment.kind == "question").first()
    if q is None:
        raise HTTPException(status_code=404, detail="Question not found on this issue")
    return q


def answer_question(db: Session, issue: Issue, user, *, question_id: str, choice: Optional[str] = None,
                    text: Optional[str] = None) -> dict:
    q = _question_or_404(db, issue, question_id)
    meta = dict(q.meta or {})
    direction, st = q_direction(meta), q_status(meta)
    if direction == "to_person":
        require_human(user, "Answering an agent's question")
    if st == "resolved":
        raise HTTPException(status_code=409, detail="This question is already resolved")
    choice = (choice or "").strip() or None
    text = (text or "").strip() or None
    if not choice and not text:
        raise HTTPException(status_code=422, detail="Write an answer" if direction == "to_agent" else "Pick an option or write an answer")
    if direction == "to_person":
        if choice and meta.get("options") and choice not in meta["options"]:
            raise HTTPException(status_code=422, detail="That isn't one of the options")
        if not choice and not meta.get("allow_other", True):
            raise HTTPException(status_code=422, detail="Pick one of the options")
    body = choice if choice and not text else (f"{choice} — {text}" if choice else text)
    a = Comment(issue_id=issue.id, author_id=user.id, body=body[:8000], kind="answer",
                meta={"question_id": str(q.id), "choice": choice})
    db.add(a)
    db.flush()
    meta["answered_by_comment_id"] = str(a.id)
    if direction == "to_person":
        meta.update(status="resolved", accepted_answer_id=str(a.id), resolved_by=user.username,
                    resolved_at=datetime.now(timezone.utc).isoformat())
    else:
        meta["status"] = "answered"
    q.meta = meta
    if direction == "to_person":
        # A person's answer to an agent's question is a decision about this issue: record it in the
        # decisions table, linked to the issue, so it shows up in Governance and the decision graph
        # rather than only as a comment pair.
        from ..models.repository import Repository
        from . import decision_capture
        decision_capture.record_issue_question_decision(
            db, issue, db.get(Repository, issue.repository_id), q, user, choice=choice, text=text)
    old_status = issue.status
    if direction == "to_person" and issue.status == "waiting" and _open_question(db, issue) is None:
        from .issue_status import set_status
        set_status(db, issue, "in_progress", actor=user, note="Question answered", record=False)
    activity_log.record_event(db, "question_answered", issue=issue, actor=user.username, actor_id=user.id,
                              old_value=old_status, new_value=issue.status, comment=body[:500])
    queue_event(db, "answer", issue, user, {"direction": direction, "question": q.body, "answer": body,
                                            "choice": choice})
    if direction == "to_agent":
        # A send-back is asked as a question and kept as a blocker feedback item (step 5): the agent's
        # answer says how it was addressed.
        from . import feedback
        feedback.address_from_answer(db, issue, q, user, body)
    db.commit()
    db.refresh(a)
    return {"answer": _comment_dict(db, a), "question": question_view(db, issue, q),
            "status": issue.status, "old_status": old_status}


def _may_accept(db: Session, issue: Issue, q: Comment, user) -> bool:
    """The asker, the repo owner, or a workspace owner/admin."""
    if q.author_id == user.id:
        return True
    from ..models.repository import Repository
    from ..models.workspace import Workspace
    from ..rbac.enforcer import get_user_roles
    repo = db.query(Repository).filter(Repository.id == issue.repository_id).first()
    if repo is not None and repo.owner_id == user.id:
        return True
    ws = db.query(Workspace).filter(Workspace.id == repo.workspace_id).first() if repo is not None and repo.workspace_id else None
    return ws is not None and (ws.owner_id == user.id or "admin" in (get_user_roles(user.username, ws.slug) or []))


def resolve_question(db: Session, issue: Issue, user, *, question_id: str, answer_id: Optional[str] = None) -> dict:
    """A person accepts the agent's answer (default: the latest) — the question is resolved."""
    require_human(user, "Accepting an answer")
    q = _question_or_404(db, issue, question_id)
    meta = dict(q.meta or {})
    if q_direction(meta) != "to_agent":
        raise HTTPException(status_code=409, detail="Answering this question already resolved it")
    if not _may_accept(db, issue, q, user):
        raise HTTPException(status_code=403, detail="Only the person who asked, or a workspace owner/admin, can accept")
    answers = [t for t in _thread(db, issue, q) if t["kind"] == "answer"]
    if not answers:
        raise HTTPException(status_code=422, detail="There's no answer to accept yet")
    chosen = next((a for a in answers if a["id"] == answer_id), None) if answer_id else answers[-1]
    if chosen is None:
        raise HTTPException(status_code=404, detail="That answer isn't on this question")
    meta.update(status="resolved", accepted_answer_id=chosen["id"], resolved_by=user.username,
                resolved_at=datetime.now(timezone.utc).isoformat())
    q.meta = meta
    activity_log.record_event(db, "question_resolved", issue=issue, actor=user.username, actor_id=user.id,
                              comment=q.body[:500])
    queue_event(db, "question_resolved", issue, user, {"question": q.body, "accepted_answer": chosen["body"]})
    db.commit()
    return question_view(db, issue, q)


def follow_up_question(db: Session, issue: Issue, user, *, question_id: str, text: str) -> dict:
    """A person isn't satisfied: add a follow-up; the question goes back to the agent (needs_more)."""
    require_human(user, "Asking a follow-up")
    q = _question_or_404(db, issue, question_id)
    meta = dict(q.meta or {})
    if q_direction(meta) != "to_agent":
        raise HTTPException(status_code=409, detail="Follow-ups are for questions asked to the agent")
    text = (text or "").strip()
    if not text:
        raise HTTPException(status_code=422, detail="Write the follow-up")
    db.add(Comment(issue_id=issue.id, author_id=user.id, body=text[:8000], kind="followup",
                   meta={"question_id": str(q.id)}))
    meta.update(status="needs_more", accepted_answer_id=None, resolved_by=None, resolved_at=None)
    q.meta = meta
    activity_log.record_event(db, "question_follow_up", issue=issue, actor=user.username, actor_id=user.id,
                              comment=text[:500])
    db.commit()
    return question_view(db, issue, q)


# ── D. subtasks ─────────────────────────────────────────────────────────────────


def subtask_rollup(db: Session, issue: Issue) -> dict:
    from . import issue_graph
    kids = issue_graph.get_children(db, issue.id)
    done = sum(1 for k in kids if (k.state == IssueState.CLOSED or getattr(k.state, "value", k.state) == "closed")
               or k.status in ("dev_done", "closed"))
    return {"total": len(kids), "done": done, "open": len(kids) - done}


def create_subtasks(db: Session, repository, parent: Issue, user, items: list[dict], *,
                    inherit: bool = True, via_key: bool = False) -> dict:
    """Create children of ``parent`` in one transaction. An item whose key already exists in the repo,
    or whose title matches an open child of the parent, is returned as existing instead."""
    from ..models.issue import IssuePriority, ISSUE_TYPES, issue_label_table
    from ..models.reference import issue_document_table
    from ..services.issue_numbering import allocate_issue_number
    from . import issue_graph
    from . import phases as phases_svc
    if not items:
        raise HTTPException(status_code=422, detail="items is empty")
    if len(items) > SUBTASKS_MAX:
        raise HTTPException(status_code=422, detail=f"At most {SUBTASKS_MAX} subtasks per call")
    children = issue_graph.get_children(db, parent.id)
    open_by_title = {norm_title(k.title): k for k in children
                     if not (k.state == IssueState.CLOSED or getattr(k.state, "value", k.state) == "closed")}
    links = []
    if inherit:
        links = db.execute(issue_document_table.select().where(
            issue_document_table.c.issue_id == parent.id)).fetchall()
    created, existing = [], []
    seen_keys: set = set()
    from ..models.user import User
    assignees: dict = {}
    for raw in items:   # resolve every assignee first, so a bad name fails the batch before anything is created
        name = (raw.get("assignee") or "").strip().lstrip("@")
        if name and name not in assignees:
            u = db.query(User).filter(User.username == name).first()
            if u is None:
                raise HTTPException(status_code=422, detail=f"No user '{name}' to assign a subtask to")
            assignees[name] = u
    for raw in items:   # and every track / phase list, for the same reason
        if raw.get("phases") is not None:
            phases_svc.validate_phases(raw.get("phases"))
        if raw.get("track"):
            phases_svc.find_track(db, repository, raw.get("track"))
    for raw in items:
        title = (raw.get("title") or "").strip()
        if not title:
            raise HTTPException(status_code=422, detail="Every subtask needs a title")
        key = (raw.get("key") or "").strip()[:80] or None
        dedupe = key or f"title:{norm_title(title)}"
        if dedupe in seen_keys:
            continue
        seen_keys.add(dedupe)
        hit = None
        if key:
            hit = db.query(Issue).filter(Issue.repository_id == repository.id, Issue.creation_key == key).first()
        if hit is None:
            hit = open_by_title.get(norm_title(title))
        if hit is not None:
            existing.append({"issue_number": hit.number, "title": hit.title, "key": key})
            continue
        prio = raw.get("priority")
        if isinstance(prio, str) and prio.lower() == "urgent":
            prio = "critical"
        try:
            prio_enum = IssuePriority(prio) if prio else parent.priority
        except ValueError:
            raise HTTPException(status_code=422, detail=f"Unknown priority '{prio}'")
        child = Issue(
            repository_id=repository.id, number=allocate_issue_number(db, repository.id),
            title=title[:255], body=raw.get("body") or "", state=IssueState.OPEN, status="open",
            type=raw.get("type") if raw.get("type") in ISSUE_TYPES else "task",
            priority=prio_enum, author_id=user.id, creation_key=key,
            created_via="agent" if via_key or acts_as_agent(user) else "human",
        )
        if inherit:
            child.release_id = parent.release_id
            child.milestone_id = parent.milestone_id
        db.add(child)
        db.flush()
        phases_svc.apply_to_subtask(db, child, parent, repository, track_key=raw.get("track"),
                                    phases=raw.get("phases"), inherit=inherit)
        who = assignees.get((raw.get("assignee") or "").strip().lstrip("@"))
        if who is not None:
            child.assignees = [who]   # routed: an agent assignee reserves the subtask (agent_team)
        issue_graph.add_dependency(db, child.id, parent.id, type="parent", created_by=user.id)
        if inherit:
            for lab in parent.labels or []:
                db.execute(issue_label_table.insert().values(issue_id=child.id, label_id=lab.id))
            for ln in links:
                db.execute(issue_document_table.insert().values(
                    issue_id=child.id, document_id=ln.document_id, is_primary=ln.is_primary,
                    linked_revision_id=ln.linked_revision_id))
        activity_log.record_event(db, "created", issue=child, actor=user.username, actor_id=user.id,
                                  comment=f"Subtask of #{parent.number}")
        open_by_title[norm_title(title)] = child
        created.append({"issue_number": child.number, "title": child.title, "key": key, "id": str(child.id),
                        "assignee": who.username if who is not None else None})
    if created:
        activity_log.record_event(db, "subtasks_created", issue=parent, actor=user.username, actor_id=user.id,
                                  new_value=str(len(created)),
                                  comment=", ".join(f"#{c['issue_number']}" for c in created[:20]))
        queue_event(db, "subtasks_created", parent, user, {
            "subtasks": [{"number": c["issue_number"], "title": c["title"]} for c in created]})
    db.commit()
    return {"parent": parent.number, "created": created, "existing": existing,
            "subtasks": subtask_rollup(db, parent)}
