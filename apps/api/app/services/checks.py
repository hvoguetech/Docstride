"""Checks — verification results as data (docs/agent-loop-plan.md, step 3).

``record`` stores what ran (kind), against what (an artifact or a commit), by whom, in which round and
phase, and the result. A check may verify one acceptance criterion: a pass marks it met with the check as
its evidence, a fail marks it not met (``acceptance_criteria.verified_by_check_id``). A **failed** check in
an open round sends the work round again (``rounds.on_check_failed``): under the workspace's round limit
the next round opens with the failure as its goal; at the limit the accountable person decides.

The done gate reads checks: an AC decided by a check, and "Checks for round N pass" — every check a phase
of the round produces (``produces: {"check": kind}``) has passed in that round.
"""
from __future__ import annotations

import re
import uuid
from typing import Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..core.actors import is_agent_account
from ..models.check import CHECK_STATUSES, Check

_SLUG = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
_LABELS = {"ci": "CI", "e2e": "e2e tests", "ac_verification": "AC verification", "manual_qa": "manual QA",
           "unit_tests": "unit tests", "device_test": "device test", "lint": "lint"}


def kind_label(kind: str) -> str:
    return _LABELS.get(kind, (kind or "check").replace("_", " "))


def _iso(dt) -> Optional[str]:
    return dt.isoformat() if dt else None


def _uuid(v) -> Optional[uuid.UUID]:
    if not v:
        return None
    try:
        return uuid.UUID(str(v))
    except ValueError:
        raise HTTPException(status_code=422, detail=f"'{v}' isn't an id")


def target_text(db: Session, target: Optional[dict]) -> str:
    """'build #12' / 'a1b2c3d' / '' — what the check ran against."""
    t = target or {}
    if t.get("artifact_id"):
        from ..models.artifact import Artifact
        a = db.get(Artifact, _uuid(t["artifact_id"]))
        n = getattr(a, "build_number", None) if a is not None else None
        if n:
            return f"build #{n}"
        return (a.label if a is not None and a.label else "an artifact")
    if t.get("commit"):
        return str(t["commit"])[:7]
    return ""


def _issue_acs(db: Session, issue) -> list:
    from ..models.document import AcceptanceCriterion
    from . import gate_checker as gc
    sections = gc.gate_checker._spec_sections(issue, db)
    if not sections:
        return []
    return (db.query(AcceptanceCriterion).filter(AcceptanceCriterion.section_id.in_([s.id for s in sections]))
            .order_by(AcceptanceCriterion.ref).all())


def _find_ac(db: Session, issue, ref: str):
    want = str(ref).strip()
    for ac in _issue_acs(db, issue):
        if str(ac.id) == want or (ac.ref or "").lower() == want.lower():
            return ac
    raise HTTPException(status_code=422, detail=f"#{issue.number} has no acceptance criterion '{ref}'")


def check_dict(db: Session, c: Check) -> dict:
    from ..models.document import AcceptanceCriterion
    ac = db.get(AcceptanceCriterion, c.acceptance_criterion_id) if c.acceptance_criterion_id else None
    return {"id": str(c.id), "kind": c.kind, "kind_label": kind_label(c.kind), "status": c.status,
            "summary": c.summary, "target": c.target, "target_text": target_text(db, c.target),
            "run_by": ({"id": str(c.run_by.id), "username": c.run_by.username,
                        "type": "agent" if is_agent_account(c.run_by) else "human"} if c.run_by else None),
            "round": c.round.number if c.round is not None else None, "phase": c.phase_key,
            "ac": {"id": str(ac.id), "ref": ac.ref} if ac is not None else None,
            "report_artifact_id": str(c.report_artifact_id) if c.report_artifact_id else None,
            "opened_round": c.opened_round.number if c.opened_round is not None else None,
            "created_at": _iso(c.created_at)}


def record(db: Session, issue, repository, actor, *, kind: str, status: str, summary: Optional[str] = None,
           artifact_id: Optional[str] = None, commit: Optional[str] = None, report_artifact_id: Optional[str] = None,
           ac: Optional[str] = None, run_id: Optional[str] = None) -> tuple[Check, dict]:
    """Store a check; update the AC it verifies; a failure the open round is waiting for goes round again. The caller
    commits, sets nothing else, and emits events (``rounds.flush_events``)."""
    from . import activity_log, rounds
    kind = (kind or "").strip().lower()
    if not _SLUG.match(kind):
        raise HTTPException(status_code=422, detail="kind is a short slug, e.g. device_test, unit_tests, e2e")
    if status not in CHECK_STATUSES:
        raise HTTPException(status_code=422, detail=f"status is one of {', '.join(CHECK_STATUSES)}")
    target = {k: v for k, v in {"artifact_id": str(_uuid(artifact_id)) if artifact_id else None,
                                "commit": (commit or "").strip() or None}.items() if v} or None
    crit = _find_ac(db, issue, ac) if ac else None
    rnd = rounds.current_round(db, issue)
    phase_key = None
    # Does a failure here send the open round round again? Only when the round is waiting for this check: the
    # caller holds the round's claimed hand-off, or the hand-off is at the phase that runs this kind of check.
    # A failure that lands after the round has moved on — the second failure of one test run, posted at the
    # same moment as the first that already opened the next round, or one while a person is being asked — is
    # kept but doesn't open yet another round.
    goes_round = False
    built = _build_round(db, issue, target)
    if built is not None and (rnd is None or built.id != rnd.id):
        rnd = built            # a check on an earlier round's build belongs to that round, and is only kept
        phase_key = next((p["key"] for p in (rnd.phases or []) if (p.get("produces") or {}).get("check") == kind), None)
    elif rnd is not None:
        h = rounds.open_handoff(db, rnd)
        producer = next((p["key"] for p in rnd.phases if (p.get("produces") or {}).get("check") == kind), None)
        if h is not None and h.status == "claimed" and h.claimed_by_id == actor.id:
            phase_key, goes_round = h.phase_key, True
        else:
            phase_key = producer
            goes_round = (h is not None and producer is not None and h.phase_key == producer
                          and not (h.result or {}).get("check_in"))
    c = Check(issue_id=issue.id, round_id=rnd.id if rnd is not None else None, phase_key=phase_key, kind=kind,
              target=target, run_by_id=actor.id, run_id=_uuid(run_id), status=status,
              summary=(summary or "").strip()[:4000] or None, report_artifact_id=_uuid(report_artifact_id),
              acceptance_criterion_id=crit.id if crit is not None else None)
    db.add(c)
    db.flush()
    db.refresh(c)
    on = target_text(db, target)
    if crit is not None and status in ("pass", "fail"):
        old = crit.status.value if hasattr(crit.status, "value") else str(crit.status)
        new = "met" if status == "pass" else "not_met"
        if old != "waived":
            crit.status = new
            crit.evidence = f"{kind_label(kind)} {status}" + (f" on {on}" if on else "") + f" — check {c.id}"
            crit.verified_by = actor.id
            crit.verified_by_check_id = c.id
            if old != new:
                activity_log.record_event(db, "ac_status_changed", issue=issue, actor=actor.username, actor_id=actor.id,
                                          old_value=old, new_value=new,
                                          comment=f"{crit.ref or 'AC'} → {'met' if status == 'pass' else 'not met'} by a {kind_label(kind)} check")
    activity_log.record_event(db, "check_recorded", issue=issue, actor=actor.username, actor_id=actor.id,
                              new_value=status, comment=f"{kind_label(kind).capitalize()}: {status}"
                              + (f" on {on}" if on else "") + (f" — {c.summary}" if c.summary else ""))
    rounds._queue(db, "check_recorded", check_id=c.id)
    outcome: dict = {}
    if status == "fail" and goes_round:
        goal = f"{kind_label(kind).capitalize()} failed" + (f" on {on}" if on else "") + (f": {c.summary}" if c.summary else "")
        outcome = rounds.on_check_failed(db, issue, repository, actor, c, goal)
        if outcome:
            issue.is_locked, issue.locked_by_id, issue.locked_at, issue.lock_reason = False, None, None, None
            from .issue_status import set_status
            set_status(db, issue, "waiting" if outcome.get("check_in") else "in_progress", actor=actor,
                       note=goal[:200])
    return c, outcome


def _build_round(db: Session, issue, target: Optional[dict]):
    """The round of the build a check names (``target.artifact_id``), if it's one of this issue's builds."""
    from ..models.artifact import Artifact
    from ..models.round import IssueRound
    aid = (target or {}).get("artifact_id")
    if not aid:
        return None
    a = db.get(Artifact, uuid.UUID(aid))
    if a is None or a.owner_type != "issue" or a.owner_id != issue.id or not a.round_id:
        return None
    return db.get(IssueRound, a.round_id)


def list_for(db: Session, issue, round_number: Optional[int] = None) -> list[dict]:
    from ..models.round import IssueRound
    q = db.query(Check).filter(Check.issue_id == issue.id)
    if round_number is not None:
        q = q.join(IssueRound, IssueRound.id == Check.round_id).filter(IssueRound.number == round_number)
    return [check_dict(db, c) for c in q.order_by(Check.created_at.desc()).all()]


def ac_check(db: Session, ac) -> Optional[dict]:
    c = db.get(Check, ac.verified_by_check_id) if getattr(ac, "verified_by_check_id", None) else None
    return check_dict(db, c) if c is not None else None


def gate_item(db: Session, issue) -> Optional[dict]:
    """"Checks for round N pass" — every check a phase of the current (or last) round produces has passed
    in that round. None when the round has no check phases."""
    from . import rounds
    closed = getattr(issue.state, "value", issue.state) == "closed"
    rnd = rounds.current_round(db, issue) or (rounds.latest_round(db, issue) if closed else None)
    if rnd is None:
        return None
    kinds = [p["produces"]["check"] for p in rnd.phases if (p.get("produces") or {}).get("check")]
    if not kinds:
        return None
    rows = db.query(Check).filter(Check.round_id == rnd.id).order_by(Check.created_at.desc()).all()
    parts, ok_all, per = [], True, []
    for k in dict.fromkeys(kinds):
        latest = next((c for c in rows if c.kind == k), None)
        ok = latest is not None and latest.status == "pass"
        ok_all = ok_all and ok
        on = target_text(db, latest.target) if latest is not None else ""
        parts.append(f"{kind_label(k).capitalize()}: " + (f"{latest.status}" + (f" on {on}" if on else "") if latest is not None
                                                          else f"not run in round {rnd.number} yet"))
        per.append({"kind": k, "kind_label": kind_label(k), "check": check_dict(db, latest) if latest is not None else None})
    return {"key": "checks", "label": f"Checks for round {rnd.number} pass", "ok": ok_all, "resolves": "agent",
            "detail": " · ".join(parts), "checks": per}
