"""Rounds and hand-offs — whose turn is it, round after round (docs/agent-loop-plan.md, step 2).

Work on an issue loops: implement → build → test → review, and again when a person sends it back. A
**round** is one pass and stores the phases in effect when it opened (``issue_rounds.phases``). Each
phase is passed on with a **hand-off** to its owner — any agent with a role, a named agent, or a person.
The open hand-off is whose turn it is: *pending* (waiting for its owner to pick it up) or *claimed*
(someone is working it, holding the issue's claim-lock).

How the existing actions map (§3 "How today's pieces map"):

* ``claim_issue`` / a person's "Pick up" — opens round 1 with the first phase claimed by the claimant; inside
  a round it takes the pending hand-off addressed to the caller (``claim_handoff``), and refuses work that
  is waiting on someone else.
* ``hand_off`` — finish my phase and pass the round on (next phase by default). Handing to a person is the
  review hand-off and goes through the dev-done path (question gate, "built from" snapshot, board status
  ``dev_done``); ``mark_dev_done`` is exactly that.
* ``send_back`` (people) — closes the round as *sent_back* and opens the next one with the reason as its
  goal, handing the first phase back to whoever did it last round.
* closing the issue (people) — accepts the round.
* releasing a claim puts the claimed hand-off back to pending, so another agent with the role can take it.

Board status stays a column for lists and the ready queue, written here: a hand-off to a person →
``dev_done``; any other open hand-off → ``in_progress``.

Events (``round_opened``, ``handoff_created``, ``handoff_claimed``) are queued on the session and emitted
after commit by ``flush_events``; a phase with ``auto: {command}`` invokes that workspace command when it
is handed to (M4), so a builder agent starts without a person relaying.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from ..core.actors import is_agent_account
from ..models.round import OPEN_HANDOFF, Handoff, IssueRound

TRIGGER_TEXT = {"initial": "Work started", "send_back": "Sent back", "feedback": "Feedback",
                "check_failed": "A check failed", "spec_change": "The spec changed", "reopened": "Reopened"}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt) -> Optional[str]:
    return dt.isoformat() if dt else None


def _ref(u) -> Optional[dict]:
    if u is None:
        return None
    return {"id": str(u.id), "username": u.username, "type": "agent" if is_agent_account(u) else "human"}


def _conflict(detail: str):
    raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail)


def _user(db: Session, username: Optional[str]):
    from ..models.user import User
    if not username:
        return None
    return db.query(User).filter(User.username == str(username).lstrip("@")).first()


# ── reads ──────────────────────────────────────────────────────────────────────

def rounds_of(db: Session, issue) -> list[IssueRound]:
    return db.query(IssueRound).filter(IssueRound.issue_id == issue.id).order_by(IssueRound.number).all()


def current_round(db: Session, issue) -> Optional[IssueRound]:
    return (db.query(IssueRound).filter(IssueRound.issue_id == issue.id, IssueRound.closed_at.is_(None))
            .order_by(IssueRound.number.desc()).first())


def latest_round(db: Session, issue) -> Optional[IssueRound]:
    return db.query(IssueRound).filter(IssueRound.issue_id == issue.id).order_by(IssueRound.number.desc()).first()


def open_handoff(db: Session, rnd: Optional[IssueRound]) -> Optional[Handoff]:
    if rnd is None:
        return None
    return (db.query(Handoff).filter(Handoff.round_id == rnd.id, Handoff.status.in_(OPEN_HANDOFF))
            .order_by(Handoff.created_at.desc()).first())


def _index(rnd: IssueRound, key: Optional[str]) -> int:
    for i, p in enumerate(rnd.phases or []):
        if p.get("key") == key:
            return i
    return -1


def phase_of(rnd: IssueRound, key: Optional[str]) -> Optional[dict]:
    i = _index(rnd, key)
    return (rnd.phases or [])[i] if i >= 0 else None


def _label(rnd: IssueRound, key: Optional[str]) -> str:
    p = phase_of(rnd, key)
    return (p or {}).get("label") or (key or "").replace("_", " ").capitalize()


def role_text(role: Optional[str]) -> str:
    """'builder' → 'a builder agent', 'ui_reviewer' → 'a ui reviewer agent'."""
    r = (role or "agent").replace("_", " ")
    return f"{'an' if r[:1] in 'aeiou' else 'a'} {r} agent"


def _accountable(db: Session, issue, repository):
    from .issue_next import accountable_person
    return accountable_person(db, issue, repository)


def agent_role_of(db: Session, user) -> Optional[str]:
    """An agent's role: its agent definition's ``role_key`` (a built-in agent's defaults to its node type),
    else the definition key itself."""
    key = getattr(user, "agent_definition_key", None)
    if not key:
        return None
    try:
        from ..models.workspace import Workspace
        from . import agent_registry
        ws = db.get(Workspace, user.agent_workspace_id) if getattr(user, "agent_workspace_id", None) else None
        agent = agent_registry.get_agent(db, ws, key)
    except Exception:  # pragma: no cover - resolution is best-effort
        agent = None
    return (getattr(agent, "role_key", None) if agent is not None else None) or key


def addressed_to(db: Session, h: Handoff, user, issue, repository) -> bool:
    """Is this hand-off for ``user``: its named agent / person, or an agent with its role."""
    if user is None:
        return False
    if h.to_kind == "agent":
        return h.to_user_id is not None and h.to_user_id == user.id
    if h.to_kind == "agent_role":
        return is_agent_account(user) and bool(h.to_role) and h.to_role in {
            agent_role_of(db, user), getattr(user, "agent_definition_key", None)}
    if h.to_kind == "person":
        if h.to_user_id is not None:
            return h.to_user_id == user.id
        person = _accountable(db, issue, repository)
        return person is not None and person.id == user.id
    return False


def may_take(db: Session, h: Handoff, user, issue, repository) -> bool:
    """Addressed to them — or a person, who may pick up any phase themselves."""
    return addressed_to(db, h, user, issue, repository) or (user is not None and not is_agent_account(user))


def target_text(db: Session, h: Handoff, issue, repository) -> str:
    if h.to_kind == "agent_role":
        return role_text(h.to_role)
    if h.to_user is not None:
        return h.to_user.username
    if h.to_kind == "person":
        p = _accountable(db, issue, repository)
        return p.username if p is not None else "the accountable person"
    return "an agent"


# ── events (emitted after commit) ──────────────────────────────────────────────

def _queue(db: Session, event: str, **ids) -> None:
    db.info.setdefault("round_events", []).append((event, ids))


async def flush_events(db: Session, repository, actor) -> None:
    """Emit the round events queued on this session and run phase ``auto`` commands. Call after commit;
    best-effort — never fails the request."""
    events = db.info.pop("round_events", [])
    if not events:
        return
    from .event_bus import event_bus
    for event, ids in events:
        try:
            rnd = db.get(IssueRound, ids["round_id"]) if ids.get("round_id") else None
            h = db.get(Handoff, ids["handoff_id"]) if ids.get("handoff_id") else None
            chk = art = None
            if ids.get("artifact_id"):
                from ..models.artifact import Artifact
                art = db.get(Artifact, ids["artifact_id"])
                rnd = art.round if art is not None else None
            if ids.get("check_id"):
                from ..models.check import Check
                chk = db.get(Check, ids["check_id"])
                rnd = chk.round if chk is not None else None
            if h is not None:
                rnd = h.round
            if rnd is None and chk is None and art is None:
                continue
            from ..models.issue import Issue
            issue = db.get(Issue, rnd.issue_id if rnd is not None else (chk.issue_id if chk is not None else art.owner_id))
            payload = _payload(db, issue, repository, rnd, h, actor)
            if art is not None:
                payload["artifact"] = {"id": str(art.id), "kind": art.kind, "build_number": art.build_number,
                                       "built_from": art.built_from, "status": art.status, "url": art.url,
                                       "phase": art.phase_key}
                payload.update({"kind": art.kind, "build_number": art.build_number})
            if chk is not None:
                from .checks import check_dict
                payload["check"] = check_dict(db, chk)
                payload.update({"kind": chk.kind, "status": chk.status})
            if event == "handoff_created" and h is not None:
                _run_auto(db, rnd, h, payload, actor)
            await event_bus.emit(event, payload)
        except Exception:  # pragma: no cover - events are best-effort
            import logging
            logging.getLogger(__name__).debug("round event %s failed", event, exc_info=True)


def _payload(db: Session, issue, repository, rnd: IssueRound, h: Optional[Handoff], actor) -> dict:
    data = {
        "issue": {"id": str(issue.id), "number": issue.number, "title": issue.title, "status": issue.status},
        "repository": {"id": str(repository.id), "name": repository.name},
        "repository_id": str(repository.id),
        "workspace_id": str(repository.workspace_id) if repository.workspace_id else None,
        "round": {"id": str(rnd.id), "number": rnd.number, "trigger": rnd.trigger, "goal": rnd.goal} if rnd is not None else None,
        "actor": {"id": str(actor.id), "username": actor.username,
                  "user_type": "agent" if is_agent_account(actor) else "human"} if actor is not None else None,
    }
    if h is not None:
        data["handoff"] = handoff_dict(db, h, issue, repository)
        # top-level keys so a command trigger can filter on them (``{"to_role": "builder"}``)
        data.update({"phase": h.phase_key, "to_kind": h.to_kind, "to_role": h.to_role,
                     "to_user": h.to_user.username if h.to_user is not None else None})
    return data


def _run_auto(db: Session, rnd: IssueRound, h: Handoff, payload: dict, actor) -> None:
    """A phase's ``auto`` command runs when the phase is handed to (not when it is claimed)."""
    from ..models.command import Command
    from . import command_dispatch
    phase = phase_of(rnd, h.phase_key) or {}
    slug = (phase.get("auto") or {}).get("command")
    ws_id = payload.get("workspace_id")
    if not slug or not ws_id or h.status != "pending":
        return
    cmd = (db.query(Command).filter(Command.workspace_id == ws_id, Command.slug == slug,
                                    Command.enabled.is_(True)).first())
    if cmd is None:
        h.result = {**(h.result or {}), "auto": {"command": slug, "error": "No enabled command with this slug"}}
        db.commit()
        return
    if command_dispatch.is_self_trigger(cmd, payload):
        return
    inv = command_dispatch.create_invocation(db, cmd, {"event": "handoff_created", "data": payload},
                                             invoked_by_id=actor.id if actor is not None else None)
    h.result = {**(h.result or {}), "auto": {"command": slug, "invocation_id": str(inv.id)}}
    db.commit()


# ── writes ─────────────────────────────────────────────────────────────────────

def _target(db: Session, issue, repository, phase: dict, prefer=None) -> dict:
    owner = phase.get("owner") or {}
    if prefer is not None:
        if is_agent_account(prefer):
            return {"to_kind": "agent", "to_role": owner.get("role"), "to_user_id": prefer.id}
        return {"to_kind": "person", "to_role": None, "to_user_id": prefer.id}
    kind = owner.get("kind")
    if kind == "agent":
        u = _user(db, owner.get("username"))
        return {"to_kind": "agent", "to_role": None, "to_user_id": u.id if u is not None else None}
    if kind == "person":
        u = _user(db, owner.get("username"))
        return {"to_kind": "person", "to_role": None, "to_user_id": u.id if u is not None else None}
    return {"to_kind": "agent_role", "to_role": owner.get("role") or "developer", "to_user_id": None}


def _new_handoff(db: Session, rnd: IssueRound, issue, repository, phase: dict, actor, *, prefer=None,
                 about=None, note=None, claimed: bool = False) -> Handoff:
    h = Handoff(round_id=rnd.id, issue_id=issue.id, phase_key=phase["key"],
                from_actor_id=actor.id if actor is not None else None, about=about or None, note=note or None,
                status="claimed" if claimed else "pending", **_target(db, issue, repository, phase, prefer))
    if claimed:
        h.claimed_by_id, h.claimed_at = actor.id, _now()
    db.add(h)
    db.flush()
    db.refresh(h)
    _queue(db, "handoff_created", handoff_id=h.id)
    if claimed:
        _queue(db, "handoff_claimed", handoff_id=h.id)
    return h


def _close(db: Session, rnd: IssueRound, actor, outcome: str, result: Optional[dict] = None) -> None:
    from ..models.issue import Issue
    from . import agent_journal
    now = _now()
    rnd.closed_at, rnd.outcome = now, outcome
    rnd.closed_by_id = actor.id if actor is not None else None
    issue = db.get(Issue, rnd.issue_id)
    if issue is not None:
        agent_journal.snapshot_plan(db, issue, rnd)   # the plan as the round leaves it (step 4)
    for h in db.query(Handoff).filter(Handoff.round_id == rnd.id, Handoff.status.in_(OPEN_HANDOFF)).all():
        h.status = "cancelled" if outcome == "superseded" else "done"
        h.done_at = now
        if result:
            h.result = {**(h.result or {}), **result}
    db.flush()


def open_round(db: Session, issue, repository, actor, *, trigger: str, goal: Optional[str] = None) -> IssueRound:
    """Close any open round as superseded and open the next with the phases in effect now."""
    from . import activity_log
    from .phases import effective
    cur = current_round(db, issue)
    if cur is not None and cur.closed_at is None:
        _close(db, cur, actor, "superseded")
    last = latest_round(db, issue)
    rnd = IssueRound(issue_id=issue.id, number=(last.number if last is not None else 0) + 1,
                     phases=effective(db, issue, repository)["phases"], trigger=trigger, goal=goal or None,
                     opened_by_id=actor.id if actor is not None else None)
    db.add(rnd)
    db.flush()
    if last is not None:
        # The next round starts with what was not finished (step 4); round 1 keeps any plan written before it.
        from . import agent_journal
        agent_journal.carry_over_plan(db, issue, rnd)
    activity_log.record_event(db, "round_opened", issue=issue, actor=actor.username if actor else None,
                              actor_id=actor.id if actor else None, new_value=f"Round {rnd.number}",
                              comment=goal or TRIGGER_TEXT.get(trigger, trigger))
    _queue(db, "round_opened", round_id=rnd.id)
    return rnd


def _claim(db: Session, h: Handoff, actor) -> Handoff:
    h.status, h.claimed_by_id, h.claimed_at = "claimed", actor.id, _now()
    _queue(db, "handoff_claimed", handoff_id=h.id)
    return h


def claimable(db: Session, issue, repository, user) -> Optional[Handoff]:
    """The pending hand-off of the open round that ``user`` may take, if any."""
    h = open_handoff(db, current_round(db, issue))
    if h is not None and h.status == "pending" and may_take(db, h, user, issue, repository):
        return h
    return None


def on_claim(db: Session, issue, repository, actor, *, handoff_only: bool = False) -> Handoff:
    """A claim (agent ``claim_issue`` / ``claim_handoff``, or a person's Pick up). Opens round 1 — or the
    next round when the issue was closed and is reopened — with the first phase claimed by the claimant;
    inside a round, takes the pending hand-off for them. Refuses (409) work waiting on someone else."""
    rnd = current_round(db, issue)
    if rnd is None:
        if handoff_only:
            _conflict(f"Nothing is handed to you on #{issue.number} — no round is open (claim_issue starts one)")
        last = latest_round(db, issue)
        rnd = open_round(db, issue, repository, actor, trigger="initial" if last is None else "reopened")
        return _new_handoff(db, rnd, issue, repository, rnd.phases[0], actor, prefer=actor, claimed=True)
    h = open_handoff(db, rnd)
    if h is None:
        done = {x.phase_key for x in rnd.handoffs if x.status == "done"}
        nxt = next((p for p in rnd.phases if p["key"] not in done), rnd.phases[0])
        return _new_handoff(db, rnd, issue, repository, nxt, actor, prefer=actor, claimed=True)
    label = _label(rnd, h.phase_key)
    if h.status == "claimed":
        if h.claimed_by_id == actor.id:
            return h
        who = h.claimed_by.username if h.claimed_by is not None else "someone"
        _conflict(f"Round {rnd.number} · {label} on #{issue.number} is being worked by {who}")
    if not may_take(db, h, actor, issue, repository):
        _conflict(f"Round {rnd.number} on #{issue.number} is waiting for {target_text(db, h, issue, repository)} "
                  f"({label}) — pick other work")
    return _claim(db, h, actor)


def on_release(db: Session, issue) -> None:
    """The claim-lock was given up: the claimed hand-off goes back to pending for its owner."""
    h = open_handoff(db, current_round(db, issue))
    if h is not None and h.status == "claimed":
        h.status, h.claimed_by_id, h.claimed_at = "pending", None, None


class HandOffPlan:
    """A validated hand-off, not yet recorded: from the open hand-off ``current`` to ``phase``.
    ``skipped`` = the phases between them that nobody worked (a person may skip; see plan_hand_off)."""

    def __init__(self, rnd: IssueRound, current: Handoff, phase: dict, to_user, skipped: Optional[list] = None):
        self.round, self.current, self.phase, self.to_user = rnd, current, phase, to_user
        self.skipped = skipped or []

    def to_person(self) -> bool:
        if self.to_user is not None:
            return not is_agent_account(self.to_user)
        return (self.phase.get("owner") or {}).get("kind") == "person"


def _is_check(p: dict) -> bool:
    """A phase nobody may jump past without doing it: a person's check, or a phase that produces something."""
    return (p.get("owner") or {}).get("kind") == "person" or bool(p.get("produces"))


def _done_in_round(rnd: IssueRound) -> set:
    """Phases worked in this round — plus those before the phase the round started at, which it never revisits."""
    worked = [x for x in rnd.handoffs if x.status != "cancelled" and not (x.result or {}).get("check_in")]
    done = {x.phase_key for x in worked if x.status == "done"}
    if worked:
        start = _index(rnd, worked[0].phase_key)
        done |= {p["key"] for p in (rnd.phases or [])[:max(start, 0)]}
    return done


def _missing_output(db: Session, issue, rnd: IssueRound, p: dict) -> Optional[str]:
    """What phase ``p`` declares it produces but hasn't, in this round; None when there's nothing missing."""
    want = p.get("produces") or {}
    if want.get("artifact"):
        from ..models.artifact import Artifact
        kind = want["artifact"]
        have = db.query(Artifact.id).filter(Artifact.owner_type == "issue", Artifact.owner_id == issue.id,
                                            Artifact.round_id == rnd.id, Artifact.kind == kind).first()
        return None if have else f"a {kind.replace('_', ' ')} (record_artifact kind={kind})"
    if want.get("check"):
        from ..models.check import Check
        kind = want["check"]
        latest = (db.query(Check).filter(Check.issue_id == issue.id, Check.round_id == rnd.id, Check.kind == kind)
                  .order_by(Check.created_at.desc()).first())
        if latest is None:
            return f"a passing {kind.replace('_', ' ')} check (record_check kind={kind})"
        if latest.status != "pass":
            return f"a passing {kind.replace('_', ' ')} check — the latest one is {latest.status}"
    return None


def open_subtasks(db: Session, issue) -> list:
    """The issue's subtasks that are still open, oldest first."""
    from . import issue_graph
    return [c for c in issue_graph.get_children(db, issue.id)
            if getattr(c.state, "value", c.state) != "closed"]


def plan_hand_off(db: Session, issue, repository, actor, *, phase: Optional[str] = None,
                  to: Optional[str] = None) -> HandOffPlan:
    """Check that ``actor`` may pass the round on, to which phase and to whom. Raises 409/422/423."""
    from .issue_next import people_with_access
    rnd = current_round(db, issue)
    if rnd is None:
        _conflict(f"No round is open on #{issue.number} — claim it first (claim_issue)")
    h = open_handoff(db, rnd)
    if h is None:
        _conflict(f"Round {rnd.number} on #{issue.number} has nothing open to hand off")
    if h.status == "claimed" and h.claimed_by_id != actor.id:
        who = h.claimed_by.username if h.claimed_by is not None else "someone else"
        raise HTTPException(status_code=status.HTTP_423_LOCKED,
                            detail=f"{_label(rnd, h.phase_key)} on #{issue.number} is claimed by {who}")
    if h.status == "pending" and not may_take(db, h, actor, issue, repository):
        _conflict(f"{_label(rnd, h.phase_key)} on #{issue.number} is waiting for "
                  f"{target_text(db, h, issue, repository)}, not you")
    cur = _index(rnd, h.phase_key)
    if phase:
        i = _index(rnd, phase)
        if i < 0:
            raise HTTPException(status_code=422, detail=f"Round {rnd.number} has no phase '{phase}' — its phases are "
                                + ", ".join(p["key"] for p in rnd.phases))
        if i <= cur:
            raise HTTPException(status_code=422, detail="A hand-off goes forward; sending work back is a person's call (send back)")
    else:
        i = cur + 1
        if i >= len(rnd.phases):
            _conflict(f"{_label(rnd, h.phase_key)} is the last phase of round {rnd.number} — "
                      "the accountable person accepts the round by closing the issue")
    nxt = rnd.phases[i]
    here = rnd.phases[cur] if 0 <= cur < len(rnd.phases) else {}
    # 1) Only a person may jump past a check — a person's phase, or one that produces something.
    skipped = list(rnd.phases[cur + 1:i])
    if skipped and is_agent_account(actor):
        checks = [p for p in skipped if _is_check(p)]
        if checks:
            raise HTTPException(status_code=422, detail=(
                f"An agent can't skip {', '.join(p.get('label') or p['key'] for p in checks)} — hand off to "
                f"{checks[0].get('label') or checks[0]['key']} (the next phase by default); a person can skip it"))
    # 2) The phase being left must have produced what it says it produces.
    missing = _missing_output(db, issue, rnd, here) if here.get("produces") else None
    if missing:
        raise HTTPException(status_code=422, detail=f"{here.get('label') or here.get('key')} produces {missing}, "
                                                    f"and there isn't one in round {rnd.number} yet")
    # 3) ``requires`` = those phases were done in this round, not just that they come earlier.
    done = _done_in_round(rnd) | {h.phase_key}
    late = [r for r in (nxt.get("requires") or []) if r not in done]
    if late:
        labels = [phase_of(rnd, r).get("label") if phase_of(rnd, r) else r for r in late]
        raise HTTPException(status_code=422, detail=f"{nxt.get('label')} requires {', '.join(labels)}, "
                                                    f"which {'isn' if len(late) == 1 else 'aren'}'t done in round {rnd.number}")
    # 4) A phase that waits for the subtasks can't be handed to while any is open.
    if nxt.get("after_subtasks"):
        still = open_subtasks(db, issue)
        if still:
            raise HTTPException(status_code=422, detail=(
                f"{nxt.get('label')} waits for the subtasks — still open: "
                + ", ".join(f"#{c.number}" for c in still[:10]) + (" …" if len(still) > 10 else "")))
    to_user = None
    if to:
        to_user = _user(db, to)
        if to_user is None:
            raise HTTPException(status_code=422, detail=f"No user named '{to}'")
        if not is_agent_account(to_user) and to_user.username not in {p["username"] for p in people_with_access(db, repository)}:
            raise HTTPException(status_code=422, detail=f"{to_user.username} doesn't have access to this project")
    return HandOffPlan(rnd, h, nxt, to_user, skipped=skipped)


def plan_review(db: Session, issue, repository, actor) -> HandOffPlan:
    """``mark_dev_done``: hand to the round's next check — the next phase a person owns or that produces
    something (else its last phase); it never jumps past a check. Opens round 1 first when the issue has none (work claimed before rounds existed)."""
    rnd = current_round(db, issue)
    if rnd is None or open_handoff(db, rnd) is None:
        on_claim(db, issue, repository, actor)
        db.flush()
        rnd = current_round(db, issue)
    h = open_handoff(db, rnd)
    if h.status == "pending" and may_take(db, h, actor, issue, repository):
        _claim(db, h, actor)
    cur = _index(rnd, h.phase_key)
    # The next check — a person's phase or one that produces something — never past one check to a later one.
    people = [i for i, p in enumerate(rnd.phases) if _is_check(p) and i > cur]
    target = people[0] if people else (len(rnd.phases) - 1 if len(rnd.phases) - 1 > cur else None)
    if target is None:
        _conflict(f"{_label(rnd, h.phase_key)} is the last phase of round {rnd.number} — nothing to hand to")
    return plan_hand_off(db, issue, repository, actor, phase=rnd.phases[target]["key"])


def hand_off(db: Session, issue, repository, actor, plan: HandOffPlan, *, about=None, note=None) -> Handoff:
    """Record a planned hand-off: the current phase is done, the next one is handed to its owner. The
    caller sets board status and the claim-lock (``apply_status``)."""
    from . import activity_log
    rnd, h = plan.round, plan.current
    now = _now()
    if h.status == "pending":
        _claim(db, h, actor)
    h.status, h.done_at = "done", now
    clean_about = {k: v for k, v in (about or {}).items() if v not in (None, "")} or None
    if clean_about or note:
        h.result = {**(h.result or {}), **({"about": clean_about} if clean_about else {}), **({"note": note} if note else {})}
    new = _new_handoff(db, rnd, issue, repository, plan.phase, actor, prefer=plan.to_user,
                       about=clean_about or h.about, note=note)
    activity_log.record_event(db, "handed_off", issue=issue, actor=actor.username, actor_id=actor.id,
                              old_value=_label(rnd, h.phase_key), new_value=plan.phase.get("label"),
                              comment=f"Round {rnd.number}: {plan.phase.get('label')} handed to "
                                      f"{target_text(db, new, issue, repository)}"
                                      + (f" (skipped {', '.join(p.get('label') or p['key'] for p in plan.skipped)})"
                                         if plan.skipped else "")
                                      + (f" — {note}" if note else ""))
    return new


def apply_status(issue, h: Handoff, db: Optional[Session] = None, actor=None) -> Optional[str]:
    """Board status + claim-lock for an open hand-off; returns the old status when it changed."""
    from .issue_status import set_status
    old = issue.status
    if h.status == "pending":
        issue.is_locked, issue.locked_by_id, issue.locked_at, issue.lock_reason = False, None, None, None
    new = "dev_done" if (h.to_kind == "person" and h.status == "pending") else "in_progress"
    set_status(db, issue, new, actor=actor, note=f"Handed off: {h.phase_key.replace('_', ' ')}" if h.phase_key else "Handed off")
    return old if issue.status != old else None


def _first_phase_doer(rnd: Optional[IssueRound]):
    """Whoever worked the round's first phase (it goes back to them in the next round)."""
    if rnd is None or not rnd.phases:
        return None
    first = rnd.phases[0]["key"]
    done = [x for x in rnd.handoffs if x.phase_key == first and x.claimed_by_id is not None]
    return done[-1].claimed_by if done else None


def _next_round(db: Session, issue, repository, actor, *, outcome: str, trigger: str, goal: str,
                result: Optional[dict] = None) -> IssueRound:
    """Close the open round with ``outcome`` and open the next with ``goal``; its first phase goes back to
    whoever did it last round (else to its owner)."""
    rnd = current_round(db, issue)
    prev = _first_phase_doer(rnd)
    if rnd is not None:
        _close(db, rnd, actor, outcome, {"outcome": outcome, "reason": goal, **(result or {})})
    new = open_round(db, issue, repository, actor, trigger=trigger, goal=goal)
    _new_handoff(db, new, issue, repository, new.phases[0], actor, prefer=prev, note=goal)
    return new


def on_send_back(db: Session, issue, repository, actor, reason: str, *, trigger: str = "send_back") -> IssueRound:
    """A person sends the round back: it closes as sent_back and the next round opens with the reason as
    its goal; its first phase goes back to whoever did it last round. ``trigger`` is "send_back" for the Send
    back button and "feedback" when a person's note of a sending-back type did it (step 3 follow-up)."""
    return _next_round(db, issue, repository, actor, outcome="sent_back", trigger=trigger, goal=reason)


def check_in_after(db: Session, repository) -> int:
    """After this many rounds a failed check waits for a person (workspace setting; default 3, 0 = never)."""
    from ..models.workspace import Workspace
    ws = db.get(Workspace, repository.workspace_id) if getattr(repository, "workspace_id", None) else None
    v = getattr(ws, "round_check_in_after", None) if ws is not None else None
    return 3 if v is None else int(v)


def on_check_failed(db: Session, issue, repository, actor, check, goal: str) -> dict:
    """A failed check (step 3). Under the workspace's round limit the round closes as check_failed and the
    next one opens with the failure as its goal, back to whoever implemented. At the limit the round stays
    open and the accountable person gets a check-in: start the next round, or send it back with a note."""
    rnd = current_round(db, issue)
    if rnd is None:
        return {}
    limit = check_in_after(db, repository)
    if limit and rnd.number >= limit:
        h = open_handoff(db, rnd)
        if h is not None:
            if h.status == "pending" and h.to_kind != "person":
                h.status = "cancelled"
            else:
                h.status = "done"
                h.result = {**(h.result or {}), "check_failed": str(check.id)}
            h.done_at = _now()
        ci = Handoff(round_id=rnd.id, issue_id=issue.id, phase_key=check.phase_key or (h.phase_key if h else rnd.phases[-1]["key"]),
                     from_actor_id=actor.id if actor is not None else None, to_kind="person", note=goal,
                     status="pending", result={"check_in": True, "check_id": str(check.id), "goal": goal})
        db.add(ci)
        db.flush()
        _queue(db, "handoff_created", handoff_id=ci.id)
        return {"check_in": True, "round": rnd.number}
    for x in rnd.handoffs:
        if x.status == "claimed" and x.claimed_by_id is not None and actor is not None and x.claimed_by_id == actor.id:
            x.result = {**(x.result or {}), "check_failed": str(check.id)}
    new = _next_round(db, issue, repository, actor, outcome="check_failed", trigger="check_failed", goal=goal,
                      result={"check_id": str(check.id)})
    check.opened_round_id = new.id
    return {"opened_round": new.number}


def continue_round(db: Session, issue, repository, user) -> IssueRound:
    """The accountable person answers a check-in: start the next round with the failure as its goal."""
    from ..core.actors import require_human
    from ..models.check import Check
    require_human(user, "Only a person can start another round")
    rnd = current_round(db, issue)
    h = open_handoff(db, rnd)
    if h is None or not (h.result or {}).get("check_in"):
        _conflict(f"Someone already started the next round on #{issue.number}.")
    check = db.get(Check, h.result.get("check_id")) if h.result.get("check_id") else None
    new = _next_round(db, issue, repository, user, outcome="check_failed", trigger="check_failed",
                      goal=h.result.get("goal") or h.note or "A check failed",
                      result={"check_id": h.result.get("check_id"), "continued_by": user.username})
    if check is not None:
        check.opened_round_id = new.id
    return new


def on_spec_change(db: Session, issue, repository, actor, goal: str) -> IssueRound:
    """A person starts the next round because a linked spec moved on (step 5). The open round closes as
    *superseded* — whoever holds a hand-off in it (an agent mid-build included) has it cancelled — and round
    N+1 opens with the change as its goal. Its first phase goes back to whoever implemented last round, as a
    pending hand-off: an agent reads the new goal in ``get_issue_next`` and takes it with ``claim_handoff``.
    The claim-lock is released with the cancelled hand-off and the board status is back to in progress."""
    new = _next_round(db, issue, repository, actor, outcome="superseded", trigger="spec_change", goal=goal,
                      result={"spec_change": True})
    issue.is_locked, issue.locked_by_id, issue.locked_at, issue.lock_reason = False, None, None, None
    from .issue_status import set_status
    set_status(db, issue, "in_progress", actor=actor, note="New round: a linked spec changed")
    return new


def on_closed(db: Session, issue, actor) -> None:
    """The issue was closed: the person accepted the open round."""
    rnd = current_round(db, issue)
    if rnd is not None:
        _close(db, rnd, actor, "accepted", {"outcome": "accepted"})


def retarget(db: Session, issue, target) -> None:
    """A person routed the issue: a pending hand-off goes to that agent (or back to its role on un-route)."""
    rnd = current_round(db, issue)
    h = open_handoff(db, rnd)
    if h is None or h.status != "pending" or h.to_kind == "person":
        return
    if target is not None:
        h.to_kind, h.to_user_id = "agent", target.id
    else:
        role = ((phase_of(rnd, h.phase_key) or {}).get("owner") or {}).get("role")
        if role:
            h.to_kind, h.to_role, h.to_user_id = "agent_role", role, None


def apply_phase_change(db: Session, issue, repository) -> None:
    """The issue's phases or track changed mid-round: done phases (and the one in hand) stay; the rest of
    the round takes the new list (§2.1)."""
    from .phases import effective
    rnd = current_round(db, issue)
    if rnd is None:
        return
    h = open_handoff(db, rnd)
    keep = {x.phase_key for x in rnd.handoffs if x.status in ("done", "claimed", "pending")}
    if h is not None:
        cur = _index(rnd, h.phase_key)
        keep |= {p["key"] for p in rnd.phases[:cur + 1]}
    kept = [p for p in rnd.phases if p["key"] in keep]
    new = [p for p in effective(db, issue, repository)["phases"] if p["key"] not in keep]
    rnd.phases = kept + new


# ── views ──────────────────────────────────────────────────────────────────────

def about_view(db: Session, about: Optional[dict]) -> Optional[dict]:
    """A hand-off's ``about`` with the build named — "APK build #2" rather than an id (step 4)."""
    if not about or not about.get("artifact_id"):
        return about
    from ..models.artifact import Artifact
    from .builds import build_text
    try:
        art = db.get(Artifact, uuid.UUID(str(about["artifact_id"])))
    except (ValueError, TypeError):
        art = None
    if art is None:
        return about
    return {**about, "artifact_text": build_text(art)}


def handoff_dict(db: Session, h: Handoff, issue, repository) -> dict:
    rnd = h.round
    return {"id": str(h.id), "round": rnd.number if rnd is not None else None, "phase": h.phase_key,
            "phase_label": _label(rnd, h.phase_key) if rnd is not None else h.phase_key, "status": h.status,
            "to": {"kind": h.to_kind, "role": h.to_role, "username": h.to_user.username if h.to_user else None,
                   "text": target_text(db, h, issue, repository)},
            "from": _ref(h.from_actor), "claimed_by": _ref(h.claimed_by), "about": about_view(db, h.about), "note": h.note,
            "auto": (h.result or {}).get("auto"), "created_at": _iso(h.created_at), "claimed_at": _iso(h.claimed_at),
            "done_at": _iso(h.done_at), "check_in": bool((h.result or {}).get("check_in")),
            "check_id": (h.result or {}).get("check_id")}


def _who(db: Session, rnd, phase: dict, h: Optional[Handoff], issue, repository, me) -> dict:
    u = None
    if h is not None:
        u = h.claimed_by or (h.to_user if h.status != "done" else None)
    if u is not None:
        kind = "you" if me is not None and u.id == me.id else ("agent" if is_agent_account(u) else "person")
        return {"kind": kind, "username": u.username, "role": None}
    owner = phase.get("owner") or {}
    if owner.get("kind") == "agent_role" or (h is not None and h.to_kind == "agent_role"):
        return {"kind": "role", "username": None, "role": (h.to_role if h is not None else None) or owner.get("role")}
    if owner.get("kind") == "person":
        p = _user(db, owner.get("username")) or _accountable(db, issue, repository)
        if p is not None:
            return {"kind": "you" if me is not None and p.id == me.id else "person", "username": p.username, "role": None}
    return {"kind": "agent" if owner.get("kind") == "agent" else "nobody", "username": owner.get("username"), "role": None}


def round_view(db: Session, issue, repository, me) -> Optional[dict]:
    """The open round (or, on a closed issue, the last one) with each phase's state and who has it."""
    closed_issue = getattr(issue.state, "value", issue.state) == "closed"
    rnd = current_round(db, issue) or (latest_round(db, issue) if closed_issue else None)
    if rnd is None:
        return None
    all_hs = [x for x in rnd.handoffs if x.status != "cancelled"]
    open_h = next((x for x in reversed(all_hs) if x.status in OPEN_HANDOFF), None)
    hs = [x for x in all_hs if not (x.result or {}).get("check_in")]
    phase_h = open_h if open_h is not None and not (open_h.result or {}).get("check_in") else None
    accepted = rnd.outcome == "accepted" or (closed_issue and rnd.closed_at is None)
    cur = _index(rnd, phase_h.phase_key) if phase_h is not None else -1
    worked_upto = max([_index(rnd, x.phase_key) for x in hs] or [-1])
    start = _index(rnd, hs[0].phase_key) if hs else 0
    steps = []
    for i, p in enumerate(rnd.phases or []):
        mine = [x for x in hs if x.phase_key == p["key"]]
        last = mine[-1] if mine else None
        if not accepted and last is not None and (last.result or {}).get("check_failed"):
            state = "failed"
        elif last is not None and last.status == "done":
            state = "done"
        elif last is None and start <= i and (0 <= i < cur or (accepted and i < worked_upto)):
            state = "skipped"            # nobody worked it this round (a person jumped past it)
        elif accepted or (0 <= i < cur):
            state = "done"
        elif phase_h is not None and phase_h.phase_key == p["key"]:
            state = "current" if phase_h.status == "claimed" else "waiting"
        else:
            state = "pending"
        steps.append({**p, "state": state, "who": _who(db, rnd, p, last, issue, repository, me),
                      "about": about_view(db, (last.result or {}).get("about") or last.about) if last is not None else None,
                      "at": _iso((last.done_at or last.claimed_at or last.created_at) if last is not None else None)})
    return {"id": str(rnd.id), "number": rnd.number, "trigger": rnd.trigger, "goal": rnd.goal,
            "opened_at": _iso(rnd.opened_at), "opened_by": _ref(rnd.opened_by),
            "closed_at": _iso(rnd.closed_at), "outcome": rnd.outcome or ("accepted" if accepted else None),
            "steps": steps, "current": phase_h.phase_key if phase_h is not None else None,
            "handoff": handoff_dict(db, open_h, issue, repository) if open_h is not None else None}


def history(db: Session, issue, exclude: Optional[str] = None) -> list[dict]:
    """Earlier rounds, newest first: outcome, goal, who worked each phase."""
    out = []
    for rnd in reversed(rounds_of(db, issue)):
        if exclude is not None and str(rnd.id) == exclude:
            continue
        chain: list[str] = []
        for x in rnd.handoffs:
            name = x.claimed_by.username if x.claimed_by is not None else None
            if name and (not chain or chain[-1] != name):
                chain.append(name)
        reason = next(((x.result or {}).get("reason") for x in rnd.handoffs if (x.result or {}).get("reason")), None)
        snap = rnd.plan_snapshot or None
        out.append({"id": str(rnd.id), "number": rnd.number, "trigger": rnd.trigger, "goal": rnd.goal,
                    "outcome": rnd.outcome, "opened_at": _iso(rnd.opened_at), "closed_at": _iso(rnd.closed_at),
                    "closed_by": _ref(rnd.closed_by), "reason": reason, "chain": chain,
                    # what the plan read when the round ended — "2 of 3 steps" (step 4); None = no plan then
                    "plan": ({"done": snap.get("done", 0), "total": snap.get("total", 0)} if snap else None)})
    return out


# ── wiring ─────────────────────────────────────────────────────────────────────

def _on_issue_closed(event_type: str, data: dict) -> None:
    """event_bus handler: a closed issue accepts its open round (whatever path closed it)."""
    from ..core.database import SessionLocal
    from ..models.issue import Issue
    from ..models.user import User
    issue_id = ((data or {}).get("issue") or {}).get("id")
    if not issue_id:
        return
    db = SessionLocal()
    try:
        issue = db.get(Issue, issue_id)
        if issue is None or current_round(db, issue) is None:
            return
        actor_id = ((data or {}).get("actor") or {}).get("id") or ((data or {}).get("user") or {}).get("id")
        try:
            actor = db.get(User, uuid.UUID(str(actor_id))) if actor_id else None
        except ValueError:
            actor = None
        on_closed(db, issue, actor)
        db.commit()
    finally:
        db.close()


def register() -> None:
    from .event_bus import event_bus
    if _on_issue_closed not in event_bus.handlers_for("issue_closed"):
        event_bus.on("issue_closed", _on_issue_closed)
