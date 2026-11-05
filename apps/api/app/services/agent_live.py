"""Agents live — one screen for every agent working in a workspace (agent-readiness M6).

* ``agents`` — each agent that holds a claim or reported in the last day: what it's on (issue, plan
  step, latest update), its state (working / waiting on a person / blocked / stuck / idle) and key
  expiry.
* ``waiting_on_you`` — open questions agents asked the caller (or anyone, when unrouted), oldest first,
  with their one-click options.
* ``ready_for_review`` — work agents handed off (dev done) that waits for a person.
* ``shipped`` — PRs / commits / hand-offs from the last day, flagged when built from an older input.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy.orm import Session

from ..core.actors import is_agent_account
from ..models.issue import Comment, Issue, IssueState
from ..models.repository import Repository
from ..models.user import User

ACTIVE_WINDOW = timedelta(days=1)


def _iso(dt) -> Optional[str]:
    return dt.isoformat() if dt else None


def _aware(dt):
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _issue_ref(issue: Issue, repos: dict) -> dict:
    owner, name = repos.get(issue.repository_id, (None, None))
    return {"owner": owner, "repo": name, "number": issue.number, "title": issue.title}


def live(db: Session, repo_ids: list, me) -> dict:
    from . import agent_journal, agent_team
    now = datetime.now(timezone.utc)
    if not repo_ids:
        return {"agents": [], "waiting_on_you": [], "waiting_on_others": 0, "ready_for_review": [],
                "shipped": [], "by_track": [], "summary": {}}
    repos = {rid: (owner, name) for rid, owner, name in
             db.query(Repository.id, User.username, Repository.name)
             .join(User, User.id == Repository.owner_id).filter(Repository.id.in_(repo_ids)).all()}
    open_issues = (db.query(Issue).filter(Issue.repository_id.in_(repo_ids), Issue.state == IssueState.OPEN))

    # ── agents: claim holders + anyone who reported recently ──
    claimed = open_issues.filter(Issue.is_locked.is_(True), Issue.locked_by_id.isnot(None)).all()
    recent = (db.query(Comment.author_id, Comment.issue_id, Comment.created_at)
              .join(Issue, Issue.id == Comment.issue_id)
              .filter(Issue.repository_id.in_(repo_ids), Comment.kind == "progress",
                      Comment.created_at >= now - ACTIVE_WINDOW)
              .order_by(Comment.created_at.desc()).all())
    by_agent: dict = {}
    for iss in claimed:
        by_agent.setdefault(iss.locked_by_id, {"claims": [], "last_issue_id": None})["claims"].append(iss)
    for author_id, issue_id, _at in recent:
        entry = by_agent.setdefault(author_id, {"claims": [], "last_issue_id": None})
        entry["last_issue_id"] = entry["last_issue_id"] or issue_id
    agents = []
    for uid, entry in by_agent.items():
        u = db.get(User, uid)
        if u is None or not is_agent_account(u):
            continue
        focus = entry["claims"][0] if entry["claims"] else (
            db.get(Issue, entry["last_issue_id"]) if entry["last_issue_id"] else None)
        lane = agent_team._lane(db, focus, now) if focus is not None else None
        state = lane["state"] if lane else "idle"
        if state in ("closed", "dev_done", "assigned", "unclaimed"):
            state = "idle"
        exp = _aware(getattr(u, "api_key_expires_at", None))
        agents.append({
            "username": u.username,
            "state": state,
            "working_on": _issue_ref(focus, repos) if focus is not None else None,
            "other_claims": [_issue_ref(i, repos) for i in entry["claims"][1:]],
            "current_step": lane["current_step"] if lane else None,
            "plan": lane["plan"] if lane else None,
            "latest": lane["latest"] if lane else None,
            "questions_waiting": lane["questions_waiting_on_people"] if lane else 0,
            "prs": lane["prs"] if lane else [],
            "key_expires_in_days": (max(0, (exp - now).days) if exp else None),
        })
    order = {"waiting_on_people": 0, "stuck": 1, "blocked": 2, "working": 3, "idle": 4}
    agents.sort(key=lambda a: (order.get(a["state"], 9), a["username"]))

    # ── questions waiting on people ──
    waiting, others = [], 0
    qs = (db.query(Comment, Issue).join(Issue, Issue.id == Comment.issue_id)
          .filter(Issue.repository_id.in_(repo_ids), Comment.kind == "question")
          .order_by(Comment.created_at).all())
    for q, iss in qs:
        meta = q.meta or {}
        if agent_journal.q_direction(meta) != "to_person" or agent_journal.q_status(meta) not in ("open", "needs_more"):
            continue
        target = meta.get("notify")
        if target and target != me.username:
            others += 1
            continue
        waiting.append({"id": str(q.id), "question": q.body, "options": meta.get("options", []),
                        "allow_other": meta.get("allow_other", True),
                        "asked_by": agent_journal._user_ref(db, q.author_id), "asked_at": _iso(q.created_at),
                        "issue": _issue_ref(iss, repos)})

    # ── handed off, waiting for review ──
    review = []
    for iss in open_issues.filter(Issue.status == "dev_done").order_by(Issue.updated_at.desc()).limit(50).all():
        from ..models.linked_pr import LinkedPullRequest
        prs = db.query(LinkedPullRequest).filter(LinkedPullRequest.issue_id == iss.id).all()
        review.append({**_issue_ref(iss, repos), "updated_at": _iso(iss.updated_at),
                       "prs": [{"number": p.github_pr_number, "url": p.github_pr_url, "state": p.state} for p in prs]})

    # ── shipped in the last day ──
    shipped = []
    from ..models.issue_file import WorkInput
    from . import issue_files
    rows = (db.query(WorkInput, Issue).join(Issue, Issue.id == WorkInput.issue_id)
            .filter(Issue.repository_id.in_(repo_ids), WorkInput.updated_at >= now - ACTIVE_WINDOW)
            .order_by(WorkInput.updated_at.desc()).limit(30).all())
    for wi, iss in rows:
        heads = issue_files._heads(issue_files.all_versions(db, iss))
        stale = issue_files._staleness(db, iss, wi, heads)
        shipped.append({"kind": wi.output_kind, "ref": wi.output_ref, "url": wi.output_url,
                        "by": agent_journal._user_ref(db, wi.created_by_id), "at": _iso(wi.updated_at),
                        "issue": _issue_ref(iss, repos), "stale": stale["stale"],
                        "stale_inputs": [s["label"] for s in stale["stale_inputs"]]})

    # ── by track: a child track's issues count under its parent too (agent-loop §2.3) ──
    from .track_rollup import rollup
    by_track = rollup(db, repo_ids)

    count = lambda st: sum(1 for a in agents if a["state"] == st)   # noqa: E731
    return {
        "agents": agents, "waiting_on_you": waiting, "waiting_on_others": others,
        "ready_for_review": review, "shipped": shipped, "by_track": by_track,
        "summary": {"agents": len(agents), "working": count("working"), "waiting": count("waiting_on_people"),
                    "stuck": count("stuck"), "blocked": count("blocked"), "questions_for_you": len(waiting),
                    "ready_for_review": len(review), "shipped_today": len(shipped)},
    }
