"""Several agents on one piece of work (docs/agent-readiness-plan.md, M5).

The pattern: a lead agent splits a parent issue into subtasks (optionally routing each to a named
agent), each agent claims one subtask and reports there, and the parent shows the whole team.

* ``team_view`` — the parent's Team card: one lane per subtask (agent, plan step, latest progress, run
  state, questions, PRs, stuck flag) plus a rollup.
* ``agent_lanes`` — on a single issue, the latest update from EACH agent that reported on it (so the
  Work card doesn't flip between agents).
* ``reserved_for_other_agent`` — a subtask assigned to an agent is reserved for it: other agents don't
  see it in their ready queue and can't claim it.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy.orm import Session

from ..core.actors import acts_as_agent, is_agent_account
from ..models.issue import Comment, Issue, IssueState

STUCK_AFTER = timedelta(minutes=30)


def _iso(dt) -> Optional[str]:
    return dt.isoformat() if dt else None


def _aware(dt):
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _closed(issue: Issue) -> bool:
    return issue.state == IssueState.CLOSED or getattr(issue.state, "value", issue.state) == "closed"


def _ref(u) -> Optional[dict]:
    return {"username": u.username, "type": "agent" if is_agent_account(u) else "human"} if u is not None else None


# ── reservation ─────────────────────────────────────────────────────────────────


def agent_assignees(issue: Issue) -> list:
    return [a for a in (issue.assignees or []) if is_agent_account(a)]


def reserved_for_other_agent(issue: Issue, user) -> Optional[str]:
    """The agent an issue is routed to, when that isn't ``user`` (an agent caller). None otherwise —
    people are never blocked, and an issue with no agent assignee is open to any agent."""
    if not acts_as_agent(user):
        return None
    agents = agent_assignees(issue)
    if not agents or any(a.id == user.id for a in agents):
        return None
    return agents[0].username


# ── lanes on one issue ────────────────────────────────────────────────────────────


def agent_lanes(db: Session, issue: Issue) -> list[dict]:
    """Latest progress from each author on this issue, newest first."""
    from . import agent_journal
    rows = (db.query(Comment).filter(Comment.issue_id == issue.id, Comment.kind == "progress")
            .order_by(Comment.created_at.desc()).limit(500).all())
    seen, lanes = set(), []
    steps = None
    for c in rows:
        if c.author_id in seen:
            continue
        seen.add(c.author_id)
        meta = c.meta or {}
        step = None
        if meta.get("step_id"):
            steps = steps if steps is not None else agent_journal._steps(db, issue)
            for i, s in enumerate(steps):
                if str(s.id) == meta["step_id"]:
                    step = {"position": i + 1, "total": len(steps), "title": s.title, "status": s.status}
        lanes.append({"actor": agent_journal._user_ref(db, c.author_id), "summary": c.body,
                      "percent": meta.get("percent"), "step": step, "updated_at": _iso(c.created_at),
                      "holds_claim": bool(issue.is_locked and issue.locked_by_id == c.author_id)})
    return lanes


# ── team view on a parent ──────────────────────────────────────────────────────────


def _lane(db: Session, child: Issue, now: datetime) -> dict:
    from ..models.linked_pr import LinkedPullRequest
    from . import agent_journal
    activity = agent_journal.agent_activity(db, child)
    plan = agent_journal.plan_view(db, child)
    current = next((s for s in plan["steps"] if s["status"] == "doing"), None) \
        or next((s for s in plan["steps"] if s["status"] == "pending"), None)
    qs = agent_journal._questions(db, child)
    open_to_people = [q for q in qs if agent_journal.q_direction(q.meta) == "to_person"
                      and agent_journal.q_status(q.meta) in ("open", "needs_more")]
    waiting_on_people = len(open_to_people)
    # The person the oldest open question names (``notify``), so the parent can say WHO is holding
    # this subtask up instead of falling back to the parent's accountable person.
    waiting_on = next(((q.meta or {}).get("notify") for q in open_to_people if (q.meta or {}).get("notify")), None)
    for_agent = sum(1 for q in qs if agent_journal.q_direction(q.meta) == "to_agent"
                    and agent_journal.q_status(q.meta) in ("open", "needs_more"))
    prs = (db.query(LinkedPullRequest).filter(LinkedPullRequest.issue_id == child.id)
           .order_by(LinkedPullRequest.created_at.desc()).all())
    stale_outputs = 0
    try:
        from . import issue_files
        stale_outputs = sum(1 for s in issue_files.snapshots(db, child) if s["stale"])
    except Exception:  # pragma: no cover - snapshots are optional context
        pass
    holder = child.locked_by if child.is_locked else None
    agent = holder or (agent_assignees(child)[0] if agent_assignees(child) else None)
    # The subtask's own accountable person: its first human assignee (same rule as
    # issue_next.accountable_person, minus the author / repo-owner fallbacks — on a subtask those
    # are usually the lead who split the work, not the person who owns this piece).
    owner = next((a for a in (child.assignees or []) if not is_agent_account(a)), None)
    last =_aware(datetime.fromisoformat(activity["updated_at"])) if activity and activity.get("updated_at") else None
    working = bool(child.is_locked) and not _closed(child) and child.status not in ("dev_done", "waiting", "blocked")
    stuck = working and (last is None and child.locked_at is not None and now - _aware(child.locked_at) > STUCK_AFTER
                         or last is not None and now - last > STUCK_AFTER)
    if _closed(child):
        state = "closed"
    elif child.status == "dev_done":
        state = "dev_done"
    elif waiting_on_people or child.status == "waiting":
        state = "waiting_on_people"
    elif child.status == "blocked":
        state = "blocked"
    elif stuck:
        state = "stuck"
    elif child.is_locked:
        state = "working"
    elif agent is not None:
        state = "assigned"
    else:
        state = "unclaimed"
    return {
        "issue_number": child.number, "title": child.title, "state": state, "status": child.status,
        "agent": _ref(agent), "claimed": bool(child.is_locked),
        "owner": _ref(owner), "waiting_on": waiting_on,
        "assignees": [_ref(a) for a in (child.assignees or [])],
        "plan": plan["rollup"] if plan["steps"] else None,
        "current_step": {"title": current["title"], "status": current["status"], "position": current["position"]}
        if current else None,
        "latest": {"summary": activity["summary"], "percent": activity.get("percent"),
                   "by": activity.get("actor"), "at": activity.get("updated_at"),
                   "run_status": activity.get("run_status")} if activity else None,
        "questions_waiting_on_people": waiting_on_people, "questions_for_agent": for_agent,
        "prs": [{"number": p.github_pr_number, "url": p.github_pr_url, "state": p.state} for p in prs],
        "stale_outputs": stale_outputs, "stuck": stuck,
    }


def team_view(db: Session, parent: Issue) -> dict:
    from . import issue_graph
    now = datetime.now(timezone.utc)
    lanes = [_lane(db, c, now) for c in issue_graph.get_children(db, parent.id)]
    lanes.sort(key=lambda l: l["issue_number"])
    count = lambda st: sum(1 for l in lanes if l["state"] == st)   # noqa: E731
    agents = {l["agent"]["username"] for l in lanes if l["agent"] and l["agent"]["type"] == "agent"}
    done = count("closed") + count("dev_done")
    return {
        "parent": parent.number, "lanes": lanes,
        "rollup": {"total": len(lanes), "done": done, "working": count("working"),
                   "waiting_on_people": count("waiting_on_people"), "blocked": count("blocked"),
                   "stuck": count("stuck"), "unclaimed": count("unclaimed") + count("assigned"),
                   "agents": len(agents),
                   "percent": round(100 * done / len(lanes)) if lanes else 0},
    }
