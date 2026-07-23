"""Lifecycle / Sprint console — one work item as the gstack 7-phase rail (atlas #384).

Maps an issue onto Think → Plan → Build → Review → Test → Ship → Reflect using the atlas primitives
that already exist (linked spec, SpecSections + ACs, AgentRuns, linked PRs, release, issue status),
each phase with a status (done | active | blocked | pending), a human-readable detail, and an
optional CTA target the UI routes. `compute_phases` is pure + unit-tested; `gather_signals` reads
the DB (reusing GateChecker's linked-spec/AC logic).

This is atlas's governed lifecycle rendered in gstack's vocabulary — it does NOT run gstack's
slash commands. The Review signal is a placeholder until the gstack↔ros adapter (#383) feeds it.
"""

from __future__ import annotations

from typing import Optional

from ..models.document import AcceptanceCriterion, ACStatus
from ..models.agent_trace import AgentRun
from ..models.issue import Issue
from ..models.linked_pr import LinkedPullRequest
from .gate_checker import GateChecker

PHASE_ORDER = ("think", "plan", "build", "review", "test", "ship", "reflect")
_DONE, _ACTIVE, _BLOCKED, _PENDING = "done", "active", "blocked", "pending"

_RUN_RUNNING = ("running", "in_progress", "queued", "pending", "dispatched")
_RUN_OK = ("completed", "succeeded", "success", "done")
_RUN_BAD = ("failed", "error", "cancelled", "canceled")


def _v(x) -> str:
    """Coerce an enum/str/None to a lowercase string."""
    if x is None:
        return ""
    return (getattr(x, "value", x) or "").lower() if not isinstance(x, str) else x.lower()


def gather_signals(db, issue: Issue) -> dict:
    """Read the phase signals for an issue from existing tables."""
    gc = GateChecker()
    docs = gc._linked_docs(issue, db)
    sections = gc._spec_sections(issue, db)
    section_ids = [s.id for s in sections]
    acs = (
        db.query(AcceptanceCriterion).filter(AcceptanceCriterion.section_id.in_(section_ids)).all()
        if section_ids else []
    )
    met = sum(1 for a in acs if _v(a.status) in (ACStatus.met.value, ACStatus.waived.value))
    runs = db.query(AgentRun).filter(AgentRun.issue_id == issue.id).all()
    latest = None
    if runs:
        latest = max(runs, key=lambda r: (getattr(r, "created_at", None) or 0)).status
    pr_count = db.query(LinkedPullRequest).filter(LinkedPullRequest.issue_id == issue.id).count()
    return {
        "has_spec": bool(docs),
        "acs_total": len(acs),
        "acs_met": met,
        "issue_status": _v(issue.status),
        "issue_state": _v(issue.state),
        "run_count": len(runs),
        "latest_run_status": _v(latest),
        "pr_count": pr_count,
        "released": issue.release_id is not None,
    }


def compute_phases(sig: dict) -> list[dict]:
    """Signals → the 7 phases (pure). Each: {key, label, status, detail, cta}."""
    has_spec = bool(sig.get("has_spec"))
    total = int(sig.get("acs_total") or 0)
    met = int(sig.get("acs_met") or 0)
    istatus = _v(sig.get("issue_status"))
    istate = _v(sig.get("issue_state"))
    runs = int(sig.get("run_count") or 0)
    latest = _v(sig.get("latest_run_status"))
    prs = int(sig.get("pr_count") or 0)
    released = bool(sig.get("released"))
    closed = istate == "closed" or istatus == "closed"
    dev_done = istatus == "dev_done"

    def phase(key, label, status, detail, cta=None):
        return {"key": key, "label": label, "status": status, "detail": detail, "cta": cta}

    out: list[dict] = []

    # Think — a spec is linked.
    out.append(phase("think", "Think", _DONE if has_spec else _PENDING,
                     "Spec linked" if has_spec else "No spec linked yet",
                     None if has_spec else {"label": "Author a spec", "target": "spec"}))

    # Plan — the spec is structured with acceptance criteria.
    if not has_spec:
        out.append(phase("plan", "Plan", _PENDING, "Link a spec first"))
    elif total == 0:
        out.append(phase("plan", "Plan", _ACTIVE, "Spec has no acceptance criteria yet",
                         {"label": "Add acceptance criteria", "target": "spec"}))
    else:
        out.append(phase("plan", "Plan", _DONE, f"{total} acceptance criteria defined"))

    # Build — an agent run has executed.
    if runs == 0 and not (closed or dev_done):
        out.append(phase("build", "Build", _PENDING, "No agent run yet",
                         {"label": "Dispatch agent", "target": "runs"}))
    elif latest in _RUN_RUNNING:
        out.append(phase("build", "Build", _ACTIVE, "Agent run in progress",
                         {"label": "View run", "target": "runs"}))
    elif latest in _RUN_BAD:
        out.append(phase("build", "Build", _BLOCKED, "Last run failed — needs attention",
                         {"label": "View run", "target": "runs"}))
    else:
        out.append(phase("build", "Build", _DONE,
                         f"{runs} run{'s' if runs != 1 else ''} executed" if runs else "Built"))

    # Review — advisory; fed by the gstack adapter (#383).
    out.append(phase("review", "Review", _DONE if (closed or dev_done) else _PENDING,
                     "Reviewed at hand-off" if (closed or dev_done) else "Wired via the gstack adapter (#383)"))

    # Test — acceptance criteria met with evidence.
    if total == 0:
        out.append(phase("test", "Test", _PENDING, "No acceptance criteria to verify"))
    elif met >= total:
        out.append(phase("test", "Test", _DONE, f"All {total} ACs met"))
    else:
        out.append(phase("test", "Test", _ACTIVE, f"{met}/{total} ACs met",
                         {"label": "Verify ACs", "target": "acs"}))

    # Ship — PR linked / released / handed off / closed.
    if closed:
        out.append(phase("ship", "Ship", _DONE, "Shipped — issue closed"))
    elif dev_done:
        out.append(phase("ship", "Ship", _ACTIVE, "Awaiting human review & close",
                         {"label": "Review & close", "target": "close"}))
    elif prs > 0 or released:
        out.append(phase("ship", "Ship", _ACTIVE,
                         ("PR linked" if prs else "") + (" · in a release" if released else "").strip(" ·")))
    else:
        out.append(phase("ship", "Ship", _PENDING, "No PR / release yet"))

    # Reflect — run analytics / attempts (churn signal).
    if closed and runs > 0:
        detail = f"{runs} attempt{'s' if runs != 1 else ''}" + (" — high churn" if runs > 2 else "")
        out.append(phase("reflect", "Reflect", _DONE, detail))
    else:
        out.append(phase("reflect", "Reflect", _PENDING,
                         f"{runs} attempt{'s' if runs != 1 else ''} so far" if runs else "Retro after ship"))

    return out


def summary_for_issue(db, issue: Issue) -> dict:
    """Endpoint payload: the phases + the current (first non-done) phase key."""
    phases = compute_phases(gather_signals(db, issue))
    current = next((p["key"] for p in phases if p["status"] != _DONE), None)
    return {"phases": phases, "current": current}
