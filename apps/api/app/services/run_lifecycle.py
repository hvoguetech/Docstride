"""Agent run lifecycle (nhi.2) — open/close runs and bind them to the bead/issue
being worked. A run is per-session; a session that touches multiple beads produces
multiple RunBead links. Run open is idempotent per session_id.

Cross-links with the beads activity log: emits run_started / run_completed events
against the bound bead's external_ref (best-effort; never fails the caller).
"""

import logging
import re
from typing import Optional

from sqlalchemy.orm import Session
from sqlalchemy import func, case

from ..models.agent_trace import AgentRun, RunBead
from ..models.issue import Issue

logger = logging.getLogger(__name__)


def _compute_spec_stale(db: Session, run: AgentRun) -> Optional[bool]:
    """True if the run's captured spec revision != the linked doc's current revision (the
    ground moved under the agent). None when the run isn't anchored to a spec revision."""
    if run.spec_revision_id is None:
        return None
    try:
        from ..models.document import Document, DocumentRevision
        rev = (
            db.query(DocumentRevision)
            .filter(DocumentRevision.id == run.spec_revision_id)
            .first()
        )
        if rev is None:
            return None
        doc = db.query(Document).filter(Document.id == rev.document_id).first()
        if doc is None:
            return None
        return doc.current_revision_id != run.spec_revision_id
    except Exception as e:  # pragma: no cover - best-effort, never fails the caller
        logger.debug("_compute_spec_stale skipped: %s", e)
        return None


def apply_event_rollups(db: Session, run: AgentRun) -> None:
    """Recompute a run's denormalized rollups from its trace events (atlas #262).

    Populates the outcome/cost columns the inspector + analytics read but which ingest
    historically left NULL — ``error_count``, ``tool_call_count``, ``subagent_count``, the
    per-type token split, ``total_tokens`` / ``total_cost`` (+ ``cost_is_exact``),
    ``turn_count`` and ``spec_stale_at_close``. Aggregates in one query; idempotent, so it is
    safe to call at transcript ingest, at close (backstop), and from the one-time backfill."""
    from ..models.agent_trace import AgentTraceEvent
    from . import cost_service

    ev = AgentTraceEvent
    row = (
        db.query(
            func.coalesce(func.sum(case((ev.is_error == True, 1), else_=0)), 0),  # noqa: E712
            func.coalesce(func.sum(case((ev.type == "tool_use", 1), else_=0)), 0),
            func.coalesce(func.sum(case((ev.type == "subagent", 1), else_=0)), 0),
            func.coalesce(func.sum(ev.input_tokens), 0),
            func.coalesce(func.sum(ev.output_tokens), 0),
            func.coalesce(func.sum(ev.cache_read_tokens), 0),
            func.coalesce(func.sum(ev.cache_creation_tokens), 0),
            func.coalesce(func.sum(ev.tokens), 0),
            func.max(ev.turn_index),
        )
        .filter(ev.run_id == run.id)
        .one()
    )
    errs, tools, subs, tin, tout, tcr, tcc, tok_sum, max_turn = row

    run.error_count = int(errs or 0)
    run.tool_call_count = int(tools or 0)
    run.subagent_count = int(subs or 0)
    run.input_tokens = int(tin or 0)
    run.output_tokens = int(tout or 0)
    run.cache_read_tokens = int(tcr or 0)
    run.cache_creation_tokens = int(tcc or 0)

    split_total = run.input_tokens + run.output_tokens + run.cache_read_tokens + run.cache_creation_tokens
    if split_total > 0:
        run.total_tokens = split_total
        cost, exact = cost_service.compute_cost_from_split(
            db, run.model,
            {
                "input": run.input_tokens, "output": run.output_tokens,
                "cache_read": run.cache_read_tokens, "cache_creation": run.cache_creation_tokens,
            },
        )
        if cost is not None:
            run.total_cost = cost
        run.cost_is_exact = exact
    else:
        # No per-type split captured (pre-split runs): keep the summed-token total +
        # blended (approximate) cost. cost_is_exact stays False.
        if tok_sum and int(tok_sum) > 0:
            run.total_tokens = int(tok_sum)
            c = cost_service.compute_total_cost(db, run.model, run.total_tokens)
            if c is not None:
                run.total_cost = c
        run.cost_is_exact = False

    if max_turn is not None:
        run.turn_count = int(max_turn) + 1

    run.spec_stale_at_close = _compute_spec_stale(db, run)


def _emit_bead_event(db: Session, event_type: str, *, issue=None,
                     bead_ref: Optional[str] = None, actor: str = "agent",
                     comment: Optional[str] = None) -> None:
    """Best-effort activity event in the caller's transaction; swallow all errors."""
    if issue is None and not bead_ref:
        return
    try:
        from .activity_log import record_event
        record_event(db, event_type, issue=issue, bead_ref=bead_ref,
                     actor=actor, comment=comment)
    except Exception as e:  # pragma: no cover - audit log is non-critical
        logger.debug("run_lifecycle record_event(%s) skipped: %s", event_type, e)


def resolve_primary_spec(db: Session, issue):
    """Return ``(document_id, current_revision_id)`` of the issue's primary linked spec, or
    ``(None, None)`` when there is none. Best-effort — never raises.

    Pick order (atlas #355): the issue's explicitly-designated PRIMARY spec link wins; if none
    is set, fall back to the legacy deterministic heuristic (oldest linked spec doc with a
    current revision). Either way every consumer agrees on the SAME document: run capture
    (``AgentRun.spec_revision_id``) and PR stamping (``LinkedPullRequest.spec_*`` — atlas #180)
    both call this, so a PR and the runs on its issue point at the same spec/revision.
    """
    if issue is None:
        return (None, None)
    try:
        from ..models.document import Document
        from ..models.reference import issue_document_table

        base = (
            db.query(Document.id, Document.current_revision_id)
            .join(issue_document_table, issue_document_table.c.document_id == Document.id)
            .filter(
                issue_document_table.c.issue_id == issue.id,
                Document.current_revision_id.isnot(None),
            )
        )
        row = (
            base.filter(issue_document_table.c.is_primary.is_(True)).first()
            or base.order_by(Document.created_at, Document.id).first()
        )
        return (row[0], row[1]) if row else (None, None)
    except Exception as e:  # pragma: no cover - best-effort, never fails the caller
        logger.debug("resolve_primary_spec skipped: %s", e)
        return (None, None)


def _capture_spec_revision(db: Session, issue) -> Optional[object]:
    """Current revision of the issue's primary linked spec at claim time (P4). Thin wrapper
    over :func:`resolve_primary_spec`; kept for the run-capture call sites. Diffing two runs'
    revisions answers "how did the spec change between attempts?"; comparing to the doc's
    current revision answers "did the ground move under the agent?"."""
    return resolve_primary_spec(db, issue)[1]


def open_run(
    db: Session,
    *,
    session_id: Optional[str] = None,
    agent_user_id=None,
    agent_name: Optional[str] = None,
    model: Optional[str] = None,
    git_branch: Optional[str] = None,
    git_commit: Optional[str] = None,
    cwd: Optional[str] = None,
) -> AgentRun:
    """Open a run, or return the existing running run for this session (idempotent
    by session_id). Backfills any metadata fields that were previously unset."""
    run = None
    if session_id:
        run = (
            db.query(AgentRun)
            .filter(AgentRun.session_id == session_id, AgentRun.status == "running")
            .order_by(AgentRun.started_at.desc())
            .first()
        )

    if run is not None:
        run.agent_user_id = run.agent_user_id or agent_user_id
        run.agent_name = run.agent_name or agent_name
        run.model = run.model or model
        run.git_branch = run.git_branch or git_branch
        run.git_commit = run.git_commit or git_commit
        run.cwd = run.cwd or cwd
        return run

    # No session match. If the caller gave no session_id (e.g. an MCP claim whose
    # session default is empty), avoid minting a duplicate "split-brain" run when the
    # agent already has exactly one running run — adopt it so the claim binds to the
    # same run the hook telemetry is populating. Guarded to a single candidate to
    # avoid wrongly merging concurrent sessions.
    if not session_id and agent_user_id is not None:
        candidates = (
            db.query(AgentRun)
            .filter(AgentRun.agent_user_id == agent_user_id, AgentRun.status == "running")
            .order_by(AgentRun.started_at.desc())
            .all()
        )
        if len(candidates) == 1:
            run = candidates[0]
            run.agent_name = run.agent_name or agent_name
            run.model = run.model or model
            run.git_branch = run.git_branch or git_branch
            run.git_commit = run.git_commit or git_commit
            run.cwd = run.cwd or cwd
            return run

    run = AgentRun(
        session_id=session_id,
        agent_user_id=agent_user_id,
        agent_name=agent_name,
        model=model,
        git_branch=git_branch,
        git_commit=git_commit,
        cwd=cwd,
        status="running",
    )
    db.add(run)
    db.flush()  # populate run.id
    return run


def bind_bead(db: Session, run: AgentRun, *, issue=None,
              bead_external_ref: Optional[str] = None) -> RunBead:
    """Link a bead/issue to a run (idempotent per (run, issue) / (run, bead_ref)).
    Sets the run's primary bead if unset and emits a run_started activity event."""
    if bead_external_ref is None and issue is not None:
        ref = getattr(issue, "external_ref", None)
        bead_external_ref = str(ref) if ref else None

    q = db.query(RunBead).filter(RunBead.run_id == run.id)
    existing = None
    if issue is not None:
        existing = q.filter(RunBead.issue_id == issue.id).first()
    elif bead_external_ref:
        existing = q.filter(RunBead.bead_external_ref == bead_external_ref).first()
    if existing is not None:
        return existing

    link = RunBead(
        run_id=run.id,
        issue_id=(issue.id if issue is not None else None),
        bead_external_ref=bead_external_ref,
        claimed_at=func.now(),
    )
    db.add(link)
    db.flush()

    # Denormalize the primary bead onto the run for convenient single-bead reads.
    if issue is not None and run.issue_id is None:
        run.issue_id = issue.id
    if not run.bead_external_ref and bead_external_ref:
        run.bead_external_ref = bead_external_ref
    # Attribute the run to the issue's repository (repo-scoped reads filter on this).
    if issue is not None and run.repository_id is None:
        run.repository_id = getattr(issue, "repository_id", None)

    # Capture the spec revision this attempt is working against (P4) — best-effort,
    # recorded once per run at the moment its primary bead is bound (the claim).
    if run.spec_revision_id is None:
        run.spec_revision_id = _capture_spec_revision(db, issue)

    _emit_bead_event(db, "run_started", issue=issue, bead_ref=bead_external_ref,
                     actor=run.agent_name or "agent", comment=f"run {run.id}")
    return link


_CLAIM_PATTERNS = (
    re.compile(r"\bbd\s+update\s+(\S+)\b[^\n]*--claim\b"),
    re.compile(r"\bbd\s+(?:update\s+)?--claim\s+(\S+)"),
    re.compile(r"\bbd\s+claim\s+(\S+)"),
)


def parse_claimed_bead(command: Optional[str]) -> Optional[str]:
    """Extract a bead id from a `bd ... --claim` / `bd claim <id>` shell command, if present.

    Lets the telemetry ingest auto-derive the task an agent claimed via the documented
    `bd` CLI fallback (rather than only via the /agent/claim-issue API)."""
    if not command:
        return None
    for pat in _CLAIM_PATTERNS:
        m = pat.search(command)
        if m:
            return m.group(1).strip().strip("'\"")
    return None


def is_linked(db: Session, run: AgentRun) -> bool:
    """True if the run already carries a task linkage (primary issue or any RunBead)."""
    if run.issue_id is not None:
        return True
    return db.query(RunBead).filter(RunBead.run_id == run.id).first() is not None


def autobind(
    db: Session,
    run: AgentRun,
    *,
    owner: Optional[str] = None,
    repo: Optional[str] = None,
    issue_number: Optional[int] = None,
    bead_ref: Optional[str] = None,
    bash_command: Optional[str] = None,
) -> Optional[RunBead]:
    """Best-effort: link an UNBOUND run to the task it's working, so task linkage no
    longer depends solely on a separate voluntary /agent/claim-issue call.

    Resolution order: explicit (owner/repo/issue_number) -> explicit bead_ref ->
    a bead id parsed from a `bd ... --claim` command. Resolves to a Postgres Issue
    when possible (full linkage incl. fleet repo-scoping); otherwise records the bead
    ref alone. Idempotent and never raises — safe to call on every ingest event."""
    try:
        from ..models.repository import Repository
        from ..models.user import User

        # Attribute the run to its repository (denormalized AgentRun.repository_id, which
        # repo-scoped reads like direction_reuse / get_prior_directions filter on) as soon
        # as we know owner/repo — NO claimed issue required. The telemetry hook forwards
        # the project's ros MCP headers (X-GPM-Owner / X-GPM-Repo) for exactly this, so
        # every captured run attributes to its repo even without a claim.
        if run.repository_id is None and owner and repo:
            repository = (
                db.query(Repository)
                .join(User, Repository.owner_id == User.id)
                .filter(User.username == owner, Repository.name == repo)
                .first()
            )
            if repository is not None:
                run.repository_id = repository.id

        if is_linked(db, run):
            return None

        issue = None
        if owner and repo and issue_number is not None:
            issue = (
                db.query(Issue)
                .join(Repository, Issue.repository_id == Repository.id)
                .join(User, Repository.owner_id == User.id)
                .filter(User.username == owner, Repository.name == repo,
                        Issue.number == issue_number)
                .first()
            )

        ref = bead_ref
        if issue is None and not ref and bash_command:
            ref = parse_claimed_bead(bash_command)
        if issue is None and ref:
            issue = db.query(Issue).filter(Issue.external_ref == ref).first()

        if issue is not None:
            return bind_bead(db, run, issue=issue)
        if ref:
            return bind_bead(db, run, bead_external_ref=ref)
    except Exception as e:  # pragma: no cover - linkage heal must never fail ingest
        logger.debug("run_lifecycle.autobind skipped: %s", e)
    return None


def close_run(db: Session, run: AgentRun, *, status: str = "completed",
              outcome: Optional[str] = None) -> AgentRun:
    """Close a running run (idempotent: a non-running run is left as-is except for a
    newly provided outcome). Emits run_completed for each bound bead."""
    if run.status == "running":
        run.status = status
        run.ended_at = func.now()
    if outcome:
        run.outcome = outcome

    # Backstop: recompute the denormalized rollups (counts, token split, cost, turns,
    # spec staleness) from whatever events exist at close — so a run that never gets a
    # transcript backfill still reports real error/tool counts + cost. Transcript ingest
    # recomputes these authoritatively afterward. Best-effort — never fail a close.
    try:
        apply_event_rollups(db, run)
    except Exception as e:  # pragma: no cover - rollups are non-critical
        logger.debug("run_lifecycle apply_event_rollups at close skipped: %s", e)

    for link in db.query(RunBead).filter(RunBead.run_id == run.id).all():
        link_issue = db.get(Issue, link.issue_id) if link.issue_id else None
        _emit_bead_event(db, "run_completed", issue=link_issue,
                         bead_ref=link.bead_external_ref,
                         actor=run.agent_name or "agent",
                         comment=f"run {run.id} {run.status}")
    return run


def touch_run(db: Session, run: AgentRun) -> None:
    """Mark a run as alive now (bump ``last_seen``). Called by the heartbeat endpoint and
    on telemetry-event ingest. A ``waiting`` run (paused for a human decision) is resumed
    back to ``running`` when activity returns; a closed run is left as-is so a late stray
    event can't resurrect a finished run's liveness."""
    if run is None:
        return
    if run.status == "waiting":
        run.status = "running"
        run.last_seen = func.now()
    elif run.status == "running":
        run.last_seen = func.now()


def pause_runs_for_issue(db: Session, issue_id, *, reason: Optional[str] = None) -> list:
    """Transition any RUNNING run bound to an issue into ``waiting`` (paused, awaiting a
    human decision) so the reaper's heartbeat-age check doesn't mark it ``stale``. Used by
    report_blocker. Returns the paused runs; each resumes automatically on its next
    heartbeat/telemetry event (see touch_run). (#221)"""
    runs = (
        db.query(AgentRun)
        .filter(AgentRun.issue_id == issue_id, AgentRun.status == "running")
        .all()
    )
    for r in runs:
        r.status = "waiting"
    return runs


def close_by_session(db: Session, session_id: str, *, status: str = "completed",
                     outcome: Optional[str] = None) -> list:
    """Close all running runs for a session (used by the SessionEnd hook, which only
    has the session_id). Returns the runs it closed."""
    runs = (
        db.query(AgentRun)
        .filter(AgentRun.session_id == session_id, AgentRun.status == "running")
        .all()
    )
    for r in runs:
        close_run(db, r, status=status, outcome=outcome)
    return runs


def repo_id_for_run(db: Session, run: AgentRun):
    """The repository a run is attributable to (via its bound issue), for fleet-frame
    tenant scoping (7i5.8). Returns the repository_id, or None when no bead is bound yet —
    the fleet SSE drops unscoped frames (fail-closed), so an unattributable run never leaks
    across tenants (and an unbound run isn't in the scoped fleet snapshot either)."""
    issue_id = run.issue_id
    if issue_id is None:
        link = (
            db.query(RunBead)
            .filter(RunBead.run_id == run.id, RunBead.issue_id.isnot(None))
            .order_by(RunBead.claimed_at.desc())
            .first()
        )
        issue_id = link.issue_id if link else None
    if issue_id is None:
        return None
    row = db.query(Issue.repository_id).filter(Issue.id == issue_id).first()
    return row[0] if row else None
