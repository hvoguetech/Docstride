"""Issue Details, derived (docs/issue-details-redesign.md).

One question the page must answer without interpretation: **who is on the hook right now, for what,
and what unblocks the next person?** Nothing here is maintained by hand — everything is derived from
state that already exists (spec readiness, routing, the claim lock, board status, open questions,
the hand-off, the close gate) and served by ``GET /issues/{n}/next`` to the page AND to agents.

* ``stage``  — Spec → Ready → Routed → Building → Waiting → Hand-off → Done, each with an owner.
* ``ledger`` — the to-do list, "you first": every item tagged with its owner (you / a named person /
  an agent / nobody yet) and only the actions that owner can take.
* ``done``   — the close gate made visible before anyone tries to close.
* ``people`` — the accountable person (answers, reviews, closes) and the agent (routed / claiming).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from ..core.actors import is_agent_account
from ..models.issue import Issue, IssueState

STAGES = ("spec", "ready", "routed", "building", "waiting", "handoff", "done")
STAGE_LABEL = {"spec": "Spec", "ready": "Ready", "routed": "Routed", "building": "Building",
               "waiting": "Waiting", "handoff": "Hand-off", "done": "Done"}


def _iso(dt) -> Optional[str]:
    return dt.isoformat() if dt else None


def _aware(dt):
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _closed(issue: Issue) -> bool:
    return issue.state == IssueState.CLOSED or getattr(issue.state, "value", issue.state) == "closed"


def _ref(u) -> Optional[dict]:
    if u is None:
        return None
    return {"id": str(u.id), "username": u.username, "type": "agent" if is_agent_account(u) else "human",
            "avatar_url": getattr(u, "avatar_url", None)}


def _owner(kind: str, user=None, me=None) -> dict:
    """Owner tag for a ledger line: you | person | agent | nobody."""
    if user is not None and me is not None and user.id == me.id:
        return {"kind": "you", "username": user.username}
    if user is not None:
        return {"kind": "agent" if is_agent_account(user) else "person", "username": user.username}
    return {"kind": kind, "username": None}


def accountable_person(db: Session, issue: Issue, repository):
    """The person who answers, reviews the hand-off and closes: the human assignee, else the author
    (when a person), else the repository owner."""
    from ..models.user import User
    for a in issue.assignees or []:
        if not is_agent_account(a):
            return a
    if issue.author is not None and not is_agent_account(issue.author):
        return issue.author
    return db.get(User, repository.owner_id)


def routable_agents(db: Session, repository) -> list[dict]:
    """Agents this issue can be routed to: agent accounts bound to the repository's workspace."""
    from ..core.actors import agent_account_clause
    from ..models.user import User
    ws_id = getattr(repository, "workspace_id", None)
    if ws_id is None:
        return []
    rows = (db.query(User).filter(agent_account_clause(User), User.agent_workspace_id == ws_id,
                                  User.api_key.isnot(None)).order_by(User.username).all())
    out = []
    for u in rows:
        cfg = u.agent_config or {}
        out.append({"username": u.username, "display_name": cfg.get("display_name") or u.username,
                    "role": u.agent_definition_key,
                    "repo_scoped": bool(u.agent_repository_id) and str(u.agent_repository_id) != str(repository.id)})
    return [a for a in out if not a["repo_scoped"]]


def people_with_access(db: Session, repository) -> list[dict]:
    """People an issue can be handed to: the repo owner, the workspace's team, and repo-confined
    members (the same sourcing as the assignee picker), people only."""
    from sqlalchemy import or_
    from ..models.repository import RepositoryMember
    from ..models.user import User
    from ..models.workspace import Workspace
    from ..rbac.enforcer import get_workspace_members
    user_ids = {repository.owner_id}
    usernames: set = set()
    if repository.workspace_id:
        ws = db.get(Workspace, repository.workspace_id)
        if ws is not None:
            if ws.owner_id:
                user_ids.add(ws.owner_id)
            try:
                usernames.update(m["username"] for m in get_workspace_members(ws.slug) if m.get("username"))
            except Exception:  # pragma: no cover - RBAC store unavailable → owner + confined members only
                pass
    user_ids.update(uid for (uid,) in db.query(RepositoryMember.user_id).filter(RepositoryMember.repository_id == repository.id))
    conds = [User.id.in_(user_ids)]
    if usernames:
        conds.append(User.username.in_(usernames))
    users = db.query(User).filter(or_(*conds)).order_by(User.username).all()
    return [{"id": str(u.id), "username": u.username, "avatar_url": u.avatar_url}
            for u in users if not is_agent_account(u)]


# ── done gate ──────────────────────────────────────────────────────────────────────


def spec_drift(db: Session, issue: Issue) -> list[dict]:
    """The linked specs whose live version moved on since the issue was pinned to them, one entry per
    document: ``{document_id, title, from, to, live_id, changed_at}`` (``from``/``to`` are version numbers)."""
    from ..models.document import Document, DocumentRevision
    from ..models.reference import issue_document_table
    from . import revision_diff
    out: list[dict] = []
    for row in db.execute(issue_document_table.select().where(issue_document_table.c.issue_id == issue.id)).fetchall():
        doc = db.get(Document, row.document_id)
        if doc is None or not row.linked_revision_id:
            continue
        live = revision_diff.live_revision(db, doc)
        pinned = db.get(DocumentRevision, row.linked_revision_id)
        if live is not None and pinned is not None and live.id != pinned.id:
            out.append({"document_id": doc.id, "title": doc.title, "from": pinned.revision_number, "to": live.revision_number,
                        "live_id": live.id, "changed_at": getattr(live, "created_at", None)})
    out.sort(key=lambda d: d["title"])
    return out


def drift_text(drift: list[dict]) -> str:
    """'Payments spec v3 to v4, Refund policy v1 to v2' — every changed document named."""
    return ", ".join(f"{d['title']} v{d['from']} to v{d['to']}" for d in drift)


def done_gate(db: Session, issue: Issue, drift: Optional[list[dict]] = None) -> dict:
    """What must be true before this issue can close, each with who resolves it."""
    from ..models.document import AcceptanceCriterion
    from ..models.linked_pr import LinkedPullRequest
    from . import agent_journal, checks, gate_checker as gc, issue_files

    items: list[dict] = []
    # acceptance criteria
    sections = gc.gate_checker._spec_sections(issue, db)
    acs = []
    if sections:
        rows = (db.query(AcceptanceCriterion).filter(AcceptanceCriterion.section_id.in_([s.id for s in sections]))
                .order_by(AcceptanceCriterion.ref).all())
        for ac in rows:
            st = ac.status.value if hasattr(ac.status, "value") else str(ac.status)
            acs.append({"id": str(ac.id), "ref": ac.ref, "description": ac.description, "status": st,
                        "evidence": ac.evidence, "ok": st == "waived" or (st == "met" and bool((ac.evidence or "").strip())),
                        "check": checks.ac_check(db, ac)})
    if acs:
        met = sum(1 for a in acs if a["ok"])
        by_check = any(a["check"] for a in acs)
        items.append({"key": "acceptance_criteria",
                      "label": (f"Acceptance criteria verified by a check ({met}/{len(acs)})" if by_check
                                else f"Acceptance criteria met with evidence ({met}/{len(acs)})"),
                      "ok": met == len(acs), "resolves": "agent",
                      "detail": ("A passing check marks a criterion met, a failing one not met; only a person can waive one."
                                 if by_check else "The agent records evidence per criterion; only a person can waive one.")})
    # checks the round's phases produce (step 3)
    round_checks = checks.gate_item(db, issue)
    if round_checks:
        items.append(round_checks)
    # open blocker feedback (step 5)
    from . import feedback
    blockers = feedback.gate_item(db, issue)
    if blockers:
        items.append(blockers)
    # PR
    prs = db.query(LinkedPullRequest).filter(LinkedPullRequest.issue_id == issue.id).all()
    items.append({"key": "pr_linked", "label": "A pull request is linked", "ok": bool(prs), "resolves": "agent",
                  "detail": ", ".join(f"#{p.github_pr_number} {p.state}" for p in prs) or "No PR yet"})
    # questions
    open_q = [q for q in agent_journal._questions(db, issue) if agent_journal.q_status(q.meta) in ("open", "needs_more")]
    items.append({"key": "questions", "label": "No open questions", "ok": not open_q,
                  "resolves": "person" if any(agent_journal.q_direction(q.meta) == "to_person" for q in open_q) else "agent",
                  "detail": f"{len(open_q)} still open" if open_q else "Nothing unanswered"})
    # spec drift (the same moved specs drive the "The spec changed" line in Next up — step 5)
    moved = spec_drift(db, issue) if drift is None else drift
    items.append({"key": "spec_current", "label": "Built against the current spec", "ok": not moved, "resolves": "person",
                  "detail": "; ".join(f"{d['title']} v{d['from']} → v{d['to']}" for d in moved) if moved else "Spec unchanged since it was linked"})
    # inputs
    stale = [s for s in issue_files.snapshots(db, issue) if s["stale"]]
    items.append({"key": "inputs_current", "label": "Outputs built from current inputs", "ok": not stale, "resolves": "agent",
                  "detail": "; ".join(i["label"] for s in stale for i in s["stale_inputs"][:2]) if stale else "No outdated inputs"})
    # configured gates
    try:
        verdict = gc.gate_checker.check_transition(issue, "closed", db)
    except Exception:  # pragma: no cover - a misconfigured gate must not break the page
        verdict = {"allowed": True, "blockers": []}
    known = {"all_acceptance_criteria_met", "has_linked_pr", "all_comments_resolved"}
    for b in verdict.get("blockers", []):
        if b.get("condition") in known:
            continue
        items.append({"key": f"gate:{b.get('condition')}", "label": b.get("message") or b.get("condition"), "ok": False,
                      "resolves": "person", "detail": b.get("gate")})
    return {"can_close": all(i["ok"] for i in items), "items": items, "acceptance_criteria": acs}


# ── stage + ledger ─────────────────────────────────────────────────────────────────


def _spec_status(db: Session, issue: Issue) -> dict:
    from . import gate_checker as gc
    from ..models.document import SPEC_CLAIMABLE_READINESS
    docs = gc.gate_checker._linked_docs(issue, db)
    not_ready = [d for d in docs if (d.readiness or "draft") not in SPEC_CLAIMABLE_READINESS or not d.is_locked]
    return {"linked": [{"id": str(d.id), "title": d.title, "readiness": d.readiness or "draft", "locked": bool(d.is_locked)}
                       for d in docs],
            "ready": not not_ready, "not_ready": [d.title for d in not_ready]}


def next_view(db: Session, issue: Issue, repository, me) -> dict:
    from . import agent_journal, agent_team, issue_graph, rounds
    from .phases import view as phases_view
    now = datetime.now(timezone.utc)
    # The open round and its open hand-off (docs/agent-loop-plan.md, step 2): whose turn it is.
    rnd = rounds.round_view(db, issue, repository, me)
    in_round = rnd is not None and rnd["closed_at"] is None and not _closed(issue)
    ho = rnd["handoff"] if in_round else None
    person = accountable_person(db, issue, repository)
    holder = issue.locked_by if issue.is_locked else None
    agents = agent_team.agent_assignees(issue)
    agent = holder if (holder is not None and is_agent_account(holder)) else (agents[0] if agents else None)
    spec = _spec_status(db, issue)
    questions = agent_journal._questions(db, issue)
    to_person = [q for q in questions if agent_journal.q_direction(q.meta) == "to_person"
                 and agent_journal.q_status(q.meta) in ("open", "needs_more")]
    to_agent = [q for q in questions if agent_journal.q_direction(q.meta) == "to_agent"
                and agent_journal.q_status(q.meta) in ("open", "needs_more")]
    activity = agent_journal.agent_activity(db, issue)
    plan = agent_journal.plan_view(db, issue)
    blocked_by = [b for b in issue_graph.get_blocked_by(db, issue.id) if b["status"] != "closed"]
    children = issue_graph.get_children(db, issue.id)
    moved = spec_drift(db, issue)
    gate = done_gate(db, issue, moved)
    last_update = _aware(datetime.fromisoformat(activity["updated_at"])) if activity and activity.get("updated_at") else None
    stuck = bool(holder is not None and is_agent_account(holder) and not _closed(issue)
                 and issue.status not in ("dev_done", "waiting", "blocked")
                 and ((last_update is None and issue.locked_at is not None and now - _aware(issue.locked_at) > agent_team.STUCK_AFTER)
                      or (last_update is not None and now - last_update > agent_team.STUCK_AFTER)))

    team = agent_team.team_view(db, issue) if children else None
    lanes = team["lanes"] if team else []
    lane_states = {l["state"] for l in lanes}

    # ── stage ──
    if _closed(issue):
        stage, stage_owner = "done", None
    elif lanes and issue.status != "dev_done" and not to_person and issue.status != "blocked":
        # A parent coordinated through subtasks: its stage is the team's.
        working = [l for l in lanes if l["state"] == "working"]
        if lane_states & {"waiting_on_people", "stuck", "blocked"}:
            held = next(l for l in lanes if l["state"] in ("waiting_on_people", "stuck", "blocked"))
            stage, stage_owner = "waiting", _lane_person(db, held, person)
        elif working:
            stage = "building"
            stage_owner = _agent_user(db, working[0]["agent"]) if len(working) == 1 else None
            if len(working) > 1:
                stage_owner = _many_agents(len(working))
        elif lane_states <= {"closed", "dev_done"}:
            stage, stage_owner = "handoff", person
        elif "assigned" in lane_states:
            routed = [l for l in lanes if l["state"] == "assigned"]
            stage = "routed"
            stage_owner = _agent_user(db, routed[0]["agent"]) if len(routed) == 1 else _many_agents(len(routed))
        else:
            stage, stage_owner = "ready", None
    elif issue.status == "dev_done":
        stage, stage_owner = "handoff", person
    elif issue.status == "blocked" or to_person or stuck:
        stage, stage_owner = "waiting", (person if (issue.status == "blocked" or stuck) else _question_target(db, to_person[0], person))
    elif holder is not None:
        stage, stage_owner = "building", holder
    elif spec["linked"] and not spec["ready"]:
        stage, stage_owner = "spec", person
    elif agent is not None:
        stage, stage_owner = "routed", agent
    else:
        stage, stage_owner = "ready", None

    # Inside a round the spec gate is behind us (claiming moved the spec to in progress): whose turn it is
    # comes from the round's open hand-off.
    if ho is not None and not lanes and stage in ("spec", "ready", "routed", "building", "handoff"):
        if ho["status"] == "claimed":
            stage, stage_owner = "building", holder
        elif ho["to"]["kind"] == "person":
            stage, stage_owner = "handoff", _agent_user(db, {"username": ho["to"]["username"]}) if ho["to"]["username"] else person
        else:
            stage, stage_owner = "routed", _agent_user(db, {"username": ho["to"]["username"]}) if ho["to"]["username"] else None

    # ── ledger: you first, then named people, then agents, then nobody ──
    ledger: list[dict] = []

    def add(owner, kind, title, detail=None, actions=None, **extra):
        ledger.append({"owner": owner, "kind": kind, "title": title, "detail": detail, "actions": actions or [], **extra})

    for q in to_person:
        target = _question_target(db, q, person)
        meta = q.meta or {}
        add(_owner("person", target, me), "answer", f"{q.author.username if q.author else 'The agent'} is waiting on {target.username if target else 'someone'}",
            q.body, [{"key": "answer", "question_id": str(q.id), "options": meta.get("options", []),
                      "allow_other": meta.get("allow_other", True)}])
    if ho is not None and ho["status"] == "pending" and ho["to"]["kind"] == "person":
        _round_person_line(db, add, issue, repository, me, person, rnd, ho, gate)
    elif issue.status == "dev_done" and not _closed(issue):
        met = next((i for i in gate["items"] if i["key"] == "acceptance_criteria"), None)
        prs = next((i for i in gate["items"] if i["key"] == "pr_linked"), None)
        add(_owner("person", person, me), "review",
            f"{holder.username + ' handed this off' if holder else 'Handed off'} — review and close",
            " · ".join(x for x in ((prs or {}).get("detail"), (met or {}).get("label")) if x),
            [{"key": "close", "label": "Review & close", "enabled": gate["can_close"]},
             {"key": "send_back", "label": "Send back"}])
    if in_round and moved:
        _spec_change_line(add, me, person, holder, rnd, moved)
    if issue.status == "blocked" and not _closed(issue):
        add(_owner("person", person, me), "blocked", "Blocked — the agent reported the spec is inadequate",
            "Fix the spec, then mark it unblocked so it can be picked up again",
            [{"key": "open_spec", "documents": spec["linked"]}, {"key": "unblock", "label": "Mark unblocked"}])
    if stuck:
        add(_owner("person", person, me), "stuck", f"{holder.username} hasn't reported for a while",
            "Nudge it, or release the claim so someone else can take over",
            [{"key": "nudge", "label": "Nudge"}, {"key": "release", "label": "Release claim"}],
            updated_at=activity.get("updated_at") if activity else _iso(issue.locked_at))
    if stage == "spec" and not in_round:
        add(_owner("person", person, me), "spec", "Agents can't claim this until the spec is approved and locked",
            "Not ready: " + ", ".join(spec["not_ready"]), [{"key": "open_spec", "documents": spec["linked"]}])
    if blocked_by and not _closed(issue):
        add(_owner("nobody"), "blocked_by", "Can't start — blocked by " + ", ".join(f"#{b['number']}" for b in blocked_by),
            "; ".join(b["title"] for b in blocked_by), [{"key": "open_issue", "number": b["number"]} for b in blocked_by])
    for q in to_agent:
        add(_owner("agent", _agent_for_question(db, issue, agent), me), "owes_answer",
            f"{(agent.username if agent else 'The agent')} owes {q.author.username if q.author else 'you'} an answer", q.body)
    if holder is not None and not stuck and issue.status not in ("dev_done", "blocked") and not _closed(issue):
        step = activity.get("step") if activity else None
        detail = (f"step {step['position']} of {step['total']}: {step['title']}" if step
                  else (activity["summary"] if activity else None))
        if activity and activity.get("percent") is not None:
            detail = f"{detail} · {activity['percent']}%"
        actions = [{"key": "ask_agent", "label": "Ask the agent"}] if is_agent_account(holder) else []
        title = f"{holder.username} is building"
        if ho is not None and ho["status"] == "claimed":
            title = f"{holder.username} is on {ho['phase_label']}"
            detail = " · ".join(x for x in (_round_detail(rnd, ho), detail) if x)
            if not is_agent_account(holder) and me is not None and me.id == holder.id:
                actions.append({"key": "hand_on", "label": _hand_on_label(rnd, ho)})
        if me is not None and (me.id == holder.id or me.id == repository.owner_id or (person is not None and me.id == person.id)):
            actions.append({"key": "release", "label": "Release claim"})
        add(_owner("agent", holder, me), "building", title, detail or "No progress posted yet", actions,
            updated_at=activity.get("updated_at") if activity else None, percent=activity.get("percent") if activity else None)
    if ho is not None and ho["status"] == "pending" and ho["to"]["kind"] != "person" and not lanes:
        phase_txt = f"{ho['phase_label']}"
        if ho["to"]["kind"] == "agent_role":
            add(_owner("nobody"), "handoff_waiting", f"Waiting for {ho['to']['text']}",
                " · ".join(x for x in (_round_detail(rnd, ho),
                                        f"any agent with the {(ho['to']['role'] or 'agent').replace('_', ' ')} role can take it") if x),
                [{"key": "route", "label": "Hand to an agent…"}, {"key": "pick_up", "label": "Pick up"}],
                updated_at=ho["created_at"])
        else:
            target = _agent_user(db, {"username": ho["to"]["username"]}) if ho["to"]["username"] else None
            add(_owner("agent", target, me), "handoff_routed",
                f"Handed to {ho['to']['text']} — waiting for it to pick up {phase_txt}", _round_detail(rnd, ho),
                [{"key": "route", "label": "Route elsewhere"}], updated_at=ho["created_at"])
    if stage == "routed" and not lanes and not in_round:
        add(_owner("agent", agent, me), "routed", f"Routed to {agent.username} — waiting for it to claim",
            "It will see this first in its ready work", [{"key": "route", "label": "Route elsewhere"}])
    if stage == "ready" and not lanes and not in_round:
        add(_owner("nobody"), "ready", "Nobody has picked this up",
            "Pick it up yourself, route it to an agent, or leave it in the queue",
            [{"key": "pick_up", "label": "Pick up"}, {"key": "route", "label": "Route to agent"}])
    # A parent: one actionable line per subtask that needs someone (people first), agents' lines after.
    for l in lanes:
        n, t, ag = l["issue_number"], l["title"], (l["agent"] or {}).get("username")
        goto = [{"key": "open_issue", "number": n}]
        # Lines that need a person go to the subtask's own person (the one its question names, else
        # its owner), not blanket to the parent's accountable person.
        lp = _lane_person(db, l, person)
        if l["state"] == "waiting_on_people":
            who = "you" if (me is not None and lp is not None and lp.id == me.id) else (lp.username if lp else "someone")
            add(_owner("person", lp, me), "child_answer", f"{ag or 'The agent'} is waiting on {who} — #{n}", t, goto)
        elif l["state"] == "stuck":
            add(_owner("person", lp, me), "child_stuck", f"No update from {ag} on #{n}", t, goto, updated_at=(l["latest"] or {}).get("at"))
        elif l["state"] == "blocked":
            add(_owner("person", lp, me), "child_blocked", f"#{n} is blocked", t, goto)
        elif l["state"] == "dev_done":
            add(_owner("person", lp, me), "child_review", f"#{n} handed off — review it", t, goto)
        elif l["state"] == "working":
            step = l["current_step"]
            add(_owner("agent", _agent_user(db, l["agent"]), me), "child_building", f"{ag} is building #{n}",
                f"{t} · step {step['position']}: {step['title']}" if step else t, [], updated_at=(l["latest"] or {}).get("at"),
                percent=(l["latest"] or {}).get("percent"))
        elif l["state"] == "assigned":
            add(_owner("agent", _agent_user(db, l["agent"]), me), "child_routed", f"Routed to {ag} — waiting for it to claim #{n}", t, goto)
        elif l["state"] == "unclaimed":
            add(_owner("nobody"), "child_ready", f"#{n} hasn't been picked up", t, goto)
    if lanes and stage == "handoff" and issue.status != "dev_done":
        add(_owner("person", person, me), "review", "All subtasks are done — review and close this",
            f"{team['rollup']['done']}/{team['rollup']['total']} subtasks done",
            [{"key": "close", "label": "Review & close", "enabled": gate["can_close"]}])
    if stage == "done":
        add(_owner("nobody"), "done", "Closed", _iso(issue.closed_at), [])

    rank = {"you": 0, "person": 1, "agent": 2, "nobody": 3}
    ledger.sort(key=lambda l: rank.get(l["owner"]["kind"], 9))

    return {
        "issue_number": issue.number,
        "stage": {"key": stage, "label": STAGE_LABEL[stage], "owner": _owner("nobody", stage_owner, me),
                  "steps": [{"key": k, "label": STAGE_LABEL[k], "state": _step_state(k, stage)} for k in STAGES]},
        # The issue's track and phases (step 1) and its rounds (step 2): the open round with each phase's
        # state and who has it, the open hand-off, and earlier rounds. ``stage`` stays for clients that read it.
        "phases": phases_view(db, issue, repository),
        "round": rnd,
        "rounds": rounds.history(db, issue, exclude=rnd["id"] if rnd else None),
        "ledger": ledger,
        "done": gate,
        "people": {
            "accountable": _ref(person),
            "agent": ({**_ref(agent), "claimed": bool(holder is not None and holder.id == agent.id),
                       "claimed_at": _iso(issue.locked_at) if holder is not None and holder.id == agent.id else None,
                       "key_expires_in_days": _days(agent.api_key_expires_at, now)} if agent is not None else None),
            "holder": _ref(holder),
            "routable_agents": routable_agents(db, repository),
            "people": people_with_access(db, repository),
        },
        "spec": spec,
        "activity": activity,
        "plan": {"version": plan["version"], "rollup": plan["rollup"]} if plan["steps"] else None,
        "team": team,
        "status": issue.status,
        "state": "closed" if _closed(issue) else "open",
    }


def _step_state(key: str, current: str) -> str:
    order = STAGES.index
    if key == current:
        return "current"
    if current == "waiting" and key == "building":
        return "done"
    return "done" if order(key) < order(current) else "pending"


def _about_text(about: Optional[dict]) -> Optional[str]:
    about = about or {}
    parts = []
    if about.get("commit"):
        parts.append(f"about {str(about['commit'])[:7]}")
    if about.get("pr"):
        parts.append(f"PR #{about['pr']}")
    if about.get("artifact_id"):
        parts.append(f"with {about['artifact_text']}" if about.get("artifact_text") else "with an artifact")
    return ", ".join(parts) or None


def _round_detail(rnd: dict, ho: dict) -> str:
    """'Round 2 · Build APK · handed off by coder-agent · about a1b2c3 · started the build-android command'."""
    parts = [f"Round {rnd['number']}", ho["phase_label"]]
    first = bool(rnd["steps"]) and ho["phase"] == rnd["steps"][0]["key"]
    if ho.get("from") and first and rnd.get("trigger") == "check_failed":
        parts.append(f"started by {ho['from']['username']} after a failed check" if ho["from"].get("type") == "human"
                     else f"after a failed check by {ho['from']['username']}")
    elif ho.get("from") and first and rnd.get("trigger") == "spec_change":
        parts.append(f"started by {ho['from']['username']} after the spec changed" if ho["from"].get("type") == "human"
                     else "after the spec changed")
    elif ho.get("from") and first and rnd.get("trigger") in ("send_back", "feedback"):
        parts.append(f"sent back by {ho['from']['username']}")
    elif ho.get("from"):
        parts.append(f"handed off by {ho['from']['username']}")
    if _about_text(ho.get("about")):
        parts.append(_about_text(ho.get("about")))
    auto = ho.get("auto") or {}
    if auto.get("invocation_id"):
        parts.append(f"started the {auto['command']} command")
    said = {(rnd.get("goal") or "").strip().lower(), ((ho.get("about") or {}).get("artifact_text") or "").strip().lower()}
    if ho.get("note") and ho["note"].strip().lower() not in said:
        parts.append(f"“{ho['note'][:120]}”")
    return " · ".join(parts)


def _hand_on_label(rnd: dict, ho: dict) -> str:
    keys = [s["key"] for s in rnd["steps"]]
    i = keys.index(ho["phase"]) if ho["phase"] in keys else -1
    nxt = rnd["steps"][i + 1]["label"] if 0 <= i < len(keys) - 1 else None
    return f"Done — hand to {nxt}" if nxt else "Done"


def _round_person_line(db: Session, add, issue: Issue, repository, me, person, rnd: dict, ho: dict, gate: dict) -> None:
    """The open hand-off is a person's: the round's review (accept & close / send back), or a person's phase
    in the middle of the round (done — hand on)."""
    target = _agent_user(db, {"username": ho["to"]["username"]}) if ho["to"]["username"] else person
    who = "you" if (me is not None and target is not None and target.id == me.id) else (target.username if target else "the accountable person")
    if ho.get("check_in"):
        _check_in_line(db, add, repository, me, target, rnd, ho)
        return
    by = ho["from"]["username"] if ho.get("from") else None
    keys = [s["key"] for s in rnd["steps"]]
    last = ho["phase"] == keys[-1] if keys else True
    if last:
        met = next((i for i in gate["items"] if i["key"] == "acceptance_criteria"), None)
        prs = next((i for i in gate["items"] if i["key"] == "pr_linked"), None)
        title = (f"{by} handed round {rnd['number']} to {who} — review it" if by
                 else f"Round {rnd['number']} is handed to {who} — review it")
        add(_owner("person", target, me), "review", title,
            " · ".join(x for x in (_about_text(ho.get("about")), (prs or {}).get("detail"), (met or {}).get("label"),
                                   f"“{ho['note'][:120]}”" if ho.get("note") else None) if x),
            [{"key": "close", "label": "Accept & close", "enabled": gate["can_close"]},
             {"key": "send_back", "label": "Send back"}], updated_at=ho["created_at"])
    else:
        add(_owner("person", target, me), "handoff_person",
            f"{by} handed {ho['phase_label']} to {who}" if by else f"{ho['phase_label']} is handed to {who}",
            _round_detail(rnd, ho),
            [{"key": "hand_on", "label": _hand_on_label(rnd, ho)}, {"key": "send_back", "label": "Send back"}],
            updated_at=ho["created_at"])


def _check_in_line(db: Session, add, repository, me, target, rnd: dict, ho: dict) -> None:
    """Past the workspace's round limit a failed check waits for the accountable person (step 3)."""
    import uuid as _uuid
    from ..models.check import Check
    from . import checks, rounds
    c = db.get(Check, _uuid.UUID(ho["check_id"])) if ho.get("check_id") else None
    n = rnd["number"]
    label = checks.kind_label(c.kind).capitalize() if c is not None else "A check"
    again = " again" if n > 1 else ""
    on = checks.target_text(db, c.target) if c is not None else ""
    by = c.run_by.username if c is not None and c.run_by is not None else None
    detail = " · ".join(x for x in (
        (f"{by}" + (f" on {on}" if on else "") + (f": “{c.summary[:160]}”" if c is not None and c.summary else "")) if by else None,
        f"after {rounds.check_in_after(db, repository)} rounds this workspace asks a person before the next one") if x)
    add(_owner("person", target, me), "check_in", f"{label} failed{again} in round {n} — start round {n + 1}?", detail,
        [{"key": "continue_round", "label": f"Start round {n + 1}"}, {"key": "send_back", "label": "Send back with a note…"}],
        updated_at=ho["created_at"])


def _spec_change_line(add, me, person, holder, rnd: dict, moved: list[dict]) -> None:
    """A linked spec moved on while a round is open (step 5): the accountable person decides — start the next
    round against the new version, or keep going on it. Agents see the line (``get_issue_next``) and wait."""
    n = rnd["number"]
    working = f"{holder.username} is on it right now — a new round hands them the new goal. " if (
        holder is not None and is_agent_account(holder) and (rnd.get("handoff") or {}).get("status") == "claimed") else ""
    stamps = [d["changed_at"] for d in moved if d.get("changed_at")]
    add(_owner("person", person, me), "spec_change", f"The spec changed ({drift_text(moved)}): start round {n + 1}?",
        f"{working}Round {n} was built against the old version. Start round {n + 1} to rework it against the new one "
        f"(round {n} closes as replaced), or keep going on the new version as it is.",
        [{"key": "start_round", "label": f"Start round {n + 1}"}, {"key": "keep_going", "label": "Keep going"}],
        updated_at=_iso(max(stamps)) if stamps else None)


def _days(exp, now) -> Optional[int]:
    exp = _aware(exp)
    return max(0, (exp - now).days) if exp else None


def _agent_user(db: Session, ref: Optional[dict]):
    from ..models.user import User
    return db.query(User).filter(User.username == ref["username"]).first() if ref and ref.get("username") else None


def _lane_person(db: Session, lane: dict, fallback):
    """The person a subtask lane needs: whoever its open question names (waiting on people), else the
    subtask's own owner (its first human assignee), else ``fallback`` (the parent's accountable person)."""
    if lane.get("state") == "waiting_on_people" and lane.get("waiting_on"):
        u = _agent_user(db, {"username": lane["waiting_on"]})
        if u is not None:
            return u
    return _agent_user(db, lane.get("owner")) or fallback


class _many_agents:
    """Stage owner stand-in when several agents are building subtasks at once."""
    def __init__(self, n: int):
        self.id, self.username, self.user_type = None, f"{n} agents", "agent"


def _question_target(db: Session, q, person):
    from ..models.user import User
    name = (q.meta or {}).get("notify")
    if name:
        u = db.query(User).filter(User.username == name).first()
        if u is not None:
            return u
    return person


def _agent_for_question(db: Session, issue: Issue, agent):
    return agent


# ── actions ─────────────────────────────────────────────────────────────────────────


def route(db: Session, issue: Issue, repository, user, agent_username: Optional[str]) -> None:
    """Route the issue to an agent (replacing any other agent assignee), or un-route with None. The
    agent assignee reserves the issue (agent_team); people assignees are untouched."""
    from fastapi import HTTPException
    from ..core.actors import require_human
    from ..models.user import User
    from . import activity_log
    require_human(user, "Only a person can route work to an agent")
    people = [a for a in (issue.assignees or []) if not is_agent_account(a)]
    target = None
    if agent_username:
        target = db.query(User).filter(User.username == agent_username.lstrip("@")).first()
        if target is None or not is_agent_account(target):
            raise HTTPException(status_code=422, detail=f"No agent named '{agent_username}'")
        if target.username not in {a["username"] for a in routable_agents(db, repository)}:
            raise HTTPException(status_code=422, detail=f"{target.username} isn't an agent of this workspace")
    before = [a.username for a in agent_team_agents(issue)]
    issue.assignees = people + ([target] if target else [])
    from . import rounds
    rounds.retarget(db, issue, target)
    activity_log.record_event(db, "routed", issue=issue, actor=user.username, actor_id=user.id,
                              old_value=", ".join(before) or "(none)", new_value=target.username if target else "(none)",
                              comment=f"Routed to {target.username}" if target else "Un-routed")
    db.commit()


def hand_to(db: Session, issue: Issue, repository, user, username: Optional[str]) -> None:
    """One control for "who gets this": an agent → route it (reserved for that agent); a person →
    they become the accountable person and any agent routing is cleared; None → un-route."""
    from fastapi import HTTPException
    from ..core.actors import require_human
    from ..models.user import User
    from . import activity_log
    require_human(user, "Only a person can hand work to someone")
    if not username:
        return route(db, issue, repository, user, None)
    target = db.query(User).filter(User.username == username.lstrip("@")).first()
    if target is None:
        raise HTTPException(status_code=422, detail=f"No user named '{username}'")
    if is_agent_account(target):
        return route(db, issue, repository, user, target.username)
    if target.username not in {p["username"] for p in people_with_access(db, repository)}:
        raise HTTPException(status_code=422, detail=f"{target.username} doesn't have access to this project")
    before = [a.username for a in (issue.assignees or [])]
    issue.assignees = [target]
    activity_log.record_event(db, "assigned", issue=issue, actor=user.username, actor_id=user.id,
                              old_value=", ".join(before) or "(none)", new_value=target.username,
                              comment=f"Handed to {target.username}")
    db.commit()


def agent_team_agents(issue: Issue):
    from . import agent_team
    return agent_team.agent_assignees(issue)


def nudge(db: Session, repository, issue: Issue, user) -> dict:
    """Ask the holding agent for a status update (a question to the agent, so it lands in its feedback)."""
    from fastapi import HTTPException
    from . import agent_journal
    holder = issue.locked_by if issue.is_locked else None
    if holder is None or not is_agent_account(holder):
        raise HTTPException(status_code=409, detail="No agent is working on this right now.")
    return agent_journal.ask_questions(db, repository, issue, user, questions=[
        "Status check: where are you on this, and is anything in the way?"], to="agent", options=[], allow_other=True)


def _where_it_is(db: Session, issue: Issue, repository) -> str:
    """Who has the issue now, for the message a second person gets when someone else already moved it on
    ("It is with coder-agent now."). Read after taking the issue lock, so it is the state the winner left."""
    from . import rounds
    if _closed(issue):
        return "It is closed."
    h = rounds.open_handoff(db, rounds.current_round(db, issue))
    if h is not None:
        who = h.claimed_by.username if h.claimed_by is not None else rounds.target_text(db, h, issue, repository)
        return f"It is with {who} now."
    if issue.is_locked and issue.locked_by is not None:
        return f"It is with {issue.locked_by.username} now."
    return "Someone already moved it on."


def send_back(db: Session, repository, issue: Issue, user, reason: str, *, item=None, trigger: str = "send_back") -> dict:
    """Return a hand-off to the agent with a reason: status back to in_progress, the reason asked as a
    question the agent must answer before handing off again.

    The Send back button files the reason as a blocker note. When a person's note of a type that sends back
    does this (``feedback.maybe_send_back``), that note is passed as ``item`` — it is the reason, so no second
    note is filed — and the next round's trigger is "feedback"."""
    from fastapi import HTTPException
    from ..core.actors import require_human
    from . import activity_log, agent_journal
    require_human(user, "Only a person can send work back")
    from . import rounds as _rounds
    _h = _rounds.open_handoff(db, _rounds.current_round(db, issue))
    if issue.status != "dev_done" and not (_h is not None and _h.status == "pending" and _h.to_kind == "person"):
        raise HTTPException(status_code=409, detail=f"This issue isn't waiting for review any more. {_where_it_is(db, issue, repository)}")
    reason = (reason or "").strip()
    if not reason:
        raise HTTPException(status_code=422, detail="Say what needs to change")
    old = issue.status
    from .issue_status import set_status
    set_status(db, issue, "in_progress", actor=user, note=f"Sent back: {reason}"[:200], record=False, force=True)
    activity_log.record_event(db, "status_changed", issue=issue, actor=user.username, actor_id=user.id,
                              old_value=old, new_value="in_progress", comment=f"Sent back: {reason}")
    # Rounds (step 2): this round closes as sent back; the next opens with the reason as its goal and its
    # first phase back with whoever did it.
    from . import rounds
    # Feedback (step 5): the reason is a blocker on the round being sent back — addressed in the next.
    from . import feedback
    if item is None:
        item = feedback.add(db, issue, user, body=reason, severity="blocker", allow_hidden=True)
    rounds.on_send_back(db, issue, repository, user, reason, trigger=trigger)
    db.commit()
    out = agent_journal.ask_questions(db, repository, issue, user, questions=[f"Sent back for changes: {reason}"],
                                      to="agent", options=[], allow_other=True)
    try:   # the question is the same remark — addressing it (mark_feedback_addressed) addresses the item
        from ..models.feedback import FeedbackItem
        item = db.get(FeedbackItem, item.id)
        item.comment_id = uuid.UUID(out["question"]["id"])
        db.commit()
    except Exception:  # pragma: no cover - the link is a convenience
        db.rollback()
    return out


def unblock(db: Session, issue: Issue, user) -> None:
    from fastapi import HTTPException
    from ..core.actors import require_human
    from . import activity_log
    require_human(user, "Only a person can unblock")
    if issue.status != "blocked":
        raise HTTPException(status_code=409, detail="Someone already unblocked this issue.")
    from .issue_status import set_status
    set_status(db, issue, "open", actor=user, note="Unblocked", record=False, force=True)
    activity_log.record_event(db, "status_changed", issue=issue, actor=user.username, actor_id=user.id,
                              old_value="blocked", new_value="open", comment="Unblocked")
    db.commit()


def spec_change(db: Session, repository, issue: Issue, user, action: str) -> dict:
    """A person decides what a changed spec means for the open round (step 5): ``start_round`` closes it as
    replaced and opens the next against the new version, ``keep_going`` just moves the pin to the new version.
    Either way the issue is re-pinned, so "Built against the current spec" turns green. Runs under the issue
    lock; the second of two simultaneous clicks finds nothing left to decide (409)."""
    from fastapi import HTTPException
    from sqlalchemy import and_
    from ..core.actors import require_human
    from ..models.reference import issue_document_table
    from . import activity_log, rounds
    require_human(user, "Only a person can decide what a spec change means")
    if action not in ("start_round", "keep_going"):
        raise HTTPException(status_code=422, detail="Choose start_round or keep_going")
    rnd = rounds.current_round(db, issue)
    moved = spec_drift(db, issue) if (rnd is not None and not _closed(issue)) else []
    if not moved:
        raise HTTPException(status_code=409, detail="Someone already handled this spec change")
    old_status = issue.status
    named = drift_text(moved)
    for d in moved:   # move the pin to the version the spec is at now
        db.execute(issue_document_table.update().where(and_(issue_document_table.c.issue_id == issue.id,
                                                            issue_document_table.c.document_id == d["document_id"]))
                   .values(linked_revision_id=d["live_id"]))
        activity_log.record_event(db, "doc_version_changed", issue=issue, repository_id=repository.id,
                                  actor=user.username, actor_id=user.id, old_value=f"v{d['from']}",
                                  new_value=f"v{d['to']}", comment=d["title"])
    if action == "keep_going":
        now_at = ", ".join(f"{d['title']} v{d['to']}" for d in moved)
        activity_log.record_event(db, "spec_change_decided", issue=issue, repository_id=repository.id,
                                  actor=user.username, actor_id=user.id,
                                  comment=f"Kept going on {now_at} without a new round")
        db.commit()
        return {"action": action, "round": rnd.number, "old_status": old_status}
    new = rounds.on_spec_change(db, issue, repository, user, f"The spec changed: {named}")
    db.commit()
    return {"action": action, "round": new.number, "old_status": old_status}
