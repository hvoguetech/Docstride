"""Lifecycle / Sprint console — one work item as a methodology's phase rail (atlas #384 / #387).

`compute_phases` is WORKFLOW-DRIVEN: it walks a workflow's phase defs `[{key, label, rule}]`
(see `services.workflows`) and applies a shared library of pure RULE functions to the issue's
signals. The rules are the stable, shared floor — spec_linked / acs_defined / run_executed /
review / acs_met / shipped / reflect — reused across methodologies; only the labels, subset, and
order differ per workflow. Signals come from existing tables (linked spec, SpecSections + ACs,
AgentRuns, linked PRs, release, issue status; reuses GateChecker).

This is atlas's governed lifecycle rendered in a methodology's vocabulary — it does not run any
agent-side slash commands; the Review signal firms up once the gstack↔ros adapter (#383) lands.
"""

from __future__ import annotations

from typing import Optional

from ..models.document import AcceptanceCriterion, ACStatus
from ..models.agent_trace import AgentRun
from ..models.issue import Issue
from ..models.linked_pr import LinkedPullRequest
from .gate_checker import GateChecker

# gstack's phase keys — the default rail order (back-compat for compute_phases(sig)).
PHASE_ORDER = ("think", "plan", "build", "review", "test", "ship", "reflect")
_DONE, _ACTIVE, _BLOCKED, _PENDING = "done", "active", "blocked", "pending"

_RUN_RUNNING = ("running", "in_progress", "queued", "pending", "dispatched")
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


# ── Rule library: signals → (status, detail, cta). Pure; shared across all workflows. ──
def _closed(sig) -> bool:
    return _v(sig.get("issue_state")) == "closed" or _v(sig.get("issue_status")) == "closed"


def _dev_done(sig) -> bool:
    return _v(sig.get("issue_status")) == "dev_done"


def _rule_spec_linked(sig):
    if sig.get("has_spec"):
        return _DONE, "Spec linked", None
    return _PENDING, "No spec linked yet", {"label": "Author a spec", "target": "spec"}


def _rule_acs_defined(sig):
    if not sig.get("has_spec"):
        return _PENDING, "Link a spec first", None
    total = int(sig.get("acs_total") or 0)
    if total == 0:
        return _ACTIVE, "No acceptance criteria yet", {"label": "Add acceptance criteria", "target": "spec"}
    return _DONE, f"{total} acceptance criteria defined", None


def _rule_run_executed(sig):
    runs = int(sig.get("run_count") or 0)
    latest = _v(sig.get("latest_run_status"))
    if runs == 0 and not (_closed(sig) or _dev_done(sig)):
        return _PENDING, "No agent run yet", {"label": "Dispatch agent", "target": "runs"}
    if latest in _RUN_RUNNING:
        return _ACTIVE, "Agent run in progress", {"label": "View run", "target": "runs"}
    if latest in _RUN_BAD:
        return _BLOCKED, "Last run failed — needs attention", {"label": "View run", "target": "runs"}
    return _DONE, (f"{runs} run{'s' if runs != 1 else ''} executed" if runs else "Built"), None


def _rule_review(sig):
    if _closed(sig) or _dev_done(sig):
        return _DONE, "Reviewed at hand-off", None
    return _PENDING, "Wired via the gstack adapter (#383)", None


def _rule_acs_met(sig):
    total = int(sig.get("acs_total") or 0)
    met = int(sig.get("acs_met") or 0)
    if total == 0:
        return _PENDING, "No acceptance criteria to verify", None
    if met >= total:
        return _DONE, f"All {total} ACs met", None
    return _ACTIVE, f"{met}/{total} ACs met", {"label": "Verify ACs", "target": "acs"}


def _rule_shipped(sig):
    if _closed(sig):
        return _DONE, "Shipped — issue closed", None
    if _dev_done(sig):
        return _ACTIVE, "Awaiting human review & close", {"label": "Review & close", "target": "close"}
    if int(sig.get("pr_count") or 0) > 0:
        return _ACTIVE, "PR linked", None
    if sig.get("released"):
        return _ACTIVE, "In a release", None
    return _PENDING, "No PR / release yet", None


def _rule_reflect(sig):
    runs = int(sig.get("run_count") or 0)
    if _closed(sig) and runs > 0:
        return _DONE, f"{runs} attempt{'s' if runs != 1 else ''}" + (" — high churn" if runs > 2 else ""), None
    return _PENDING, (f"{runs} attempt{'s' if runs != 1 else ''} so far" if runs else "Retro after ship"), None


RULES = {
    "spec_linked": _rule_spec_linked,
    "acs_defined": _rule_acs_defined,
    "run_executed": _rule_run_executed,
    "review": _rule_review,
    "acs_met": _rule_acs_met,
    "shipped": _rule_shipped,
    "reflect": _rule_reflect,
}


def compute_phases(sig: dict, phase_defs: Optional[list[dict]] = None) -> list[dict]:
    """Signals + a workflow's phase defs → the rendered phases (pure). Each phase def is
    ``{key, label, rule}``; the rule (from RULES) maps signals → status/detail/cta. Defaults to the
    gstack rail when no phase_defs are given (back-compat)."""
    if phase_defs is None:
        from . import workflows
        phase_defs = workflows.get_workflow(workflows.DEFAULT_WORKFLOW)["phases"]
    out: list[dict] = []
    for pd in phase_defs:
        rule = RULES.get(pd.get("rule"))
        status, detail, cta = rule(sig) if rule else (_PENDING, "", None)
        out.append({"key": pd["key"], "label": pd["label"], "status": status,
                    "detail": detail, "cta": cta})
    return out


def summary_for_issue(db, issue: Issue, workflow_slug: Optional[str] = None,
                      repository=None) -> dict:
    """Endpoint payload: the phases for the chosen (or active) workflow + the current phase key +
    the available workflows for the switcher."""
    from . import workflows
    wf = (workflows.get_workflow(workflow_slug) if workflow_slug
          else workflows.resolve_active_workflow(db, repository=repository))
    phases = compute_phases(gather_signals(db, issue), wf["phases"])
    current = next((p["key"] for p in phases if p["status"] != _DONE), None)
    return {"workflow": wf["slug"], "workflow_name": wf["name"], "phases": phases,
            "current": current, "available": workflows.available()}
