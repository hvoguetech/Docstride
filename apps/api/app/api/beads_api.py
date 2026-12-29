"""Beads integration API — direct Dolt database connection, no duplication."""

from fastapi import APIRouter, Depends, HTTPException, Query, Header
from pydantic import BaseModel
from typing import Optional
from sqlalchemy.orm import Session
from datetime import datetime, timezone

from ..core.database import get_db
from ..core.security import generate_api_key as new_api_key, set_user_api_key
from ..core.access import ensure_repo_access
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..models.user import User
from ..models.document import SpecSection, AcceptanceCriterion, Document
from ..models.issue import Issue, IssueState, IssuePriority, Milestone, ISSUE_TYPES
from ..models.release import Release
from ..models.repository import Repository
from ..services import issue_graph, activity_log
from ..core.actors import acts_as_agent
from ..core.issue_lock import lock_issue

router = APIRouter()


def _get_repository_or_404(owner: str, repo: str, db: Session, current_user: User) -> Repository:
    repository = db.query(Repository) \
        .join(User, Repository.owner_id == User.id) \
        .filter(User.username == owner, Repository.name == repo) \
        .first()
    if not repository:
        raise HTTPException(status_code=404, detail="Repository not found")
    ensure_repo_access(repository, current_user, db)
    return repository


# Bead int priority (0=urgent,1=high,2=normal,3=low,4=backlog) -> Issue priority name.
_BEAD_PRIORITY_MAP = {0: "critical", 1: "high", 2: "normal", 3: "low", 4: "low"}
_PRIORITY_NAME_TO_ENUM = {
    "critical": IssuePriority.CRITICAL,
    "urgent": IssuePriority.CRITICAL,  # bead priority 0
    "high": IssuePriority.HIGH,
    "normal": IssuePriority.NORMAL,
    "low": IssuePriority.LOW,
    "backlog": IssuePriority.LOW,  # bead priority 4
}


def _int_priority_to_enum(value, default: IssuePriority) -> IssuePriority:
    """Map a bead priority to an IssuePriority enum, falling back to ``default`` when
    missing/unrecognised. Accepts the int form (0=urgent..4=backlog, incl. int-as-string
    like ``"2"``) and the name form (``"high"``/``"HIGH"``) so a loosely-typed subtask
    dict can't silently downgrade an intended priority."""
    if value is None:
        return default
    try:
        name = _BEAD_PRIORITY_MAP.get(int(value))
        if name:
            return _PRIORITY_NAME_TO_ENUM.get(name, default)
    except (TypeError, ValueError):
        pass
    if isinstance(value, str):
        return _PRIORITY_NAME_TO_ENUM.get(value.strip().lower(), default)
    return default

# The only statuses a bead may be moved to via the API. Validating against this set
# (a) rejects typos/garbage and (b) makes the close door reachable by EXACTLY one
# value ('closed'), so the AC-at-close gate cannot be sidestepped with a novel
# free-text status. Mirrors models.issue.ISSUE_STATUSES.
_BEAD_STATUSES = {"open", "in_progress", "dev_done", "closed", "blocked"}
# The status that means "this work is finished" — the back door the F16 gate guards.
# ('done' was removed: it can never reach here since update_bead validates status against
# _BEAD_STATUSES, which has no 'done'.)
_BEAD_CLOSE_STATUSES = {"closed"}


async def _emit_issue_event(event_type: str, issue: Issue, repository: Repository, user,
                            old_state: Optional[str] = None) -> None:
    """Emit the same automation events the /issues routes do, so work an agent creates or closes
    through these routes still fires automations, command triggers and notifications (agent-first
    P0.4). Best-effort: an event-bus failure never fails the write."""
    try:
        from ..services.event_bus import event_bus
        state = str(issue.state.value) if getattr(issue, "state", None) is not None else "open"
        payload = {
            "issue": {
                "id": str(issue.id), "title": issue.title, "number": issue.number, "state": state,
                "priority": str(issue.priority.value) if getattr(issue, "priority", None) is not None else "normal",
            },
            "actor": {"id": str(user.id), "username": user.username,
                      "user_type": getattr(user, "user_type", "human")},
            "repository": {"id": str(repository.id), "name": repository.name},
        }
        if event_type == "issue_closed":
            payload.update(old_state=old_state, new_state=state)
            await event_bus.emit("issue_state_changed", payload)
        await event_bus.emit(event_type, payload)
    except Exception:  # pragma: no cover - events are best-effort
        pass


def _gate_and_close_bead(
    db: Session, repository: Repository, bead_id: str, actor: str, reason: str = "", user=None,
) -> dict:
    """Shared, gated close path for a bead — the SINGLE back door for closing
    spec-linked work in the Dolt store.

    F16 invariant: if this bead mirrors a Postgres Issue linked to a spec with
    acceptance criteria, the same AC-at-close gate that guards the REST close path
    runs here. A spec-linked bead cannot be closed in Dolt until every acceptance
    criterion is met-with-evidence (or waived). Non-spec beads (no Postgres mirror,
    or no linked spec) stay freely closeable.

    Both POST /beads/{id}/close and PATCH /beads/{id} (status=closed) funnel through
    here so neither door can close work the other would refuse. Raises HTTPException
    409 (before any Dolt write) when blocked; commits the Postgres readiness advance
    and section sync on success.
    """
    from ..services.gate_checker import gate_checker

    # Resolve the issue the SAME way every other bead route does — by external_ref,
    # issue NUMBER, or UUID (issue_graph.resolve_issue). The old external_ref-only
    # lookup silently missed Postgres-native issues (external_ref NULL, created via
    # create_task) referenced by number: pg_issue came back None, the state mutation
    # was skipped, and this still returned {"status": "closed"} — a phantom close
    # that left the issue open + locked (atlas #145).
    pg_issue = issue_graph.resolve_issue(db, repository.id, bead_id)

    # Dolt is gone (P3): an unresolved ref is genuinely unknown, not a mirror-less
    # Dolt bead. Fail loudly (404) instead of reporting a close that mutated nothing.
    if pg_issue is None:
        raise HTTPException(status_code=404, detail=f"Issue {bead_id} not found")

    # Close gate parity with PATCH /issues/{n}: an agent may only close an issue it holds the lock on.
    already_closed = getattr(pg_issue, "state", None) == IssueState.CLOSED
    if (user is not None and acts_as_agent(user) and not already_closed
            and not (pg_issue.is_locked and pg_issue.locked_by_id == user.id)):
        raise HTTPException(
            status_code=423,
            detail="Agents must hold the issue lock to close it. Claim/lock the issue first.",
        )

    # AC-at-close gate — only meaningful when a spec-linked Issue exists. Reuse the
    # shared checker so REST and bead close paths enforce identical invariants. If
    # blocked, return 409 with the unmet criteria and do NOT touch Dolt.
    if pg_issue is not None:
        result = gate_checker.check_transition(pg_issue, "closed", db)
        if not result["allowed"]:
            raise HTTPException(
                status_code=409,
                detail={
                    "message": "Cannot close bead: linked spec acceptance criteria not satisfied",
                    "bead_id": bead_id,
                    "blockers": result["blockers"],
                },
            )

    # Staleness gate (ENFORCED): a bead cannot close if its spec moved under the agent
    # since they claimed it. Postgres-backed (P4): compares the run's captured
    # spec_revision_id to the linked Document's current_revision_id. Fail-open (no captured
    # revision -> not stale), and we swallow any infra error, so this blocks ONLY when
    # staleness is positively confirmed.
    from ..services.spec_transactions import spec_tx
    try:
        stale = spec_tx.check_stale_pg(db, pg_issue) if pg_issue is not None else {"stale": False}
    except Exception:
        stale = {"stale": False}
    if stale.get("stale"):
        raise HTTPException(
            status_code=409,
            detail={
                "message": "Cannot close bead: the spec changed since you started — re-read and reconcile",
                "bead_id": bead_id,
                "reason": "spec_stale",
                "changes": stale.get("changes", []),
            },
        )

    # Close on Postgres: set the canonical open/closed `state`, the richer board
    # `status`, and closed_at. pg_issue is None for a non-spec bead with no Postgres
    # mirror — nothing to mutate, but still record the event so the close is logged
    # (preserves the "non-spec beads stay freely closeable" contract).
    # Capture the prior board status for an accurate event. Skip the mutation + event when
    # the issue is already closed so a retried close is an idempotent no-op (no closed_at
    # re-stamp, no spurious 'closed' event with a bogus old_value).
    prior_status = pg_issue.status if pg_issue is not None else "open"
    already_closed = pg_issue is not None and pg_issue.state == IssueState.CLOSED

    if pg_issue is not None:
        if not already_closed:
            pg_issue.state = IssueState.CLOSED
            from ..services.issue_status import set_status, source_of
            set_status(db, pg_issue, "closed", actor=user, source=source_of(user, chosen=True),
                       note="Closed", record=False, force=True)
            pg_issue.closed_at = datetime.now(timezone.utc)
        # A closed issue must NEVER remain locked/claimed. Release the claim lock on every close
        # (idempotent — also heals a stuck lock, the atlas #145 "closed + still locked" residue).
        pg_issue.is_locked = False
        pg_issue.locked_by_id = None
        pg_issue.locked_at = None
        pg_issue.lock_reason = None

    if not already_closed:
        activity_log.record_event(
            db, "closed", issue=pg_issue, bead_ref=bead_id, actor=actor,
            old_value=prior_status, new_value="closed", comment=reason,
        )

    # Successful close: advance the linked spec's readiness lifecycle to 'done' (F16)
    # and mark the linked spec section implemented — both sourced from Postgres now
    # (the section link is SpecSection.linked_issue_id, NOT Issue.external_ref which is
    # the bead id).
    if pg_issue is not None:
        gate_checker.advance_specs_to_done(pg_issue, db)
        section = db.query(SpecSection).filter(
            SpecSection.linked_issue_id == pg_issue.id
        ).first()
        if section:
            section.status = "implemented"
        db.commit()
        # #346 state-transition integrity: assert the post-condition on a FRESH read — a close
        # takes effect or errors; it can never report success while the state is unchanged. This
        # is what retires the client-side verify-after-close guardrail.
        db.refresh(pg_issue)
        if pg_issue.state != IssueState.CLOSED or pg_issue.is_locked:
            raise HTTPException(
                status_code=500,
                detail=(f"Close did not take effect for {bead_id} "
                        f"(state={getattr(pg_issue.state, 'value', pg_issue.state)}, "
                        f"is_locked={pg_issue.is_locked})"),
            )

    # Authoritative post-state (re-read), not a hard-coded literal.
    return {
        "status": pg_issue.status if pg_issue is not None else "closed",
        "state": "closed",
        "bead_id": bead_id,
        "reason": reason,
        "is_locked": bool(pg_issue.is_locked) if pg_issue is not None else False,
    }


# NOTE (P3): the POST /beads/sync-issues bridge (one-way Dolt->Postgres mirror) and its
# helpers (_bead_to_issue_fields / _bead_parent_id / _ancestor_epic_id / _bead_column /
# _sync_project_board, the "Beads" Kanban board) were removed — Dolt is gone, so there is
# nothing to mirror. Issues are now created directly in Postgres (decompose, REST). The
# board's only writer was this bridge; any pre-existing "Beads" Project/Card rows are
# orphaned but read nowhere.


class SyncSectionsRequest(BaseModel):
    document_id: str


class GenerateApiKeyResponse(BaseModel):
    api_key: str
    username: str


class CreateBeadRequest(BaseModel):
    title: str
    description: str = ""
    priority: int = 2  # 0=urgent, 1=high, 2=normal, 3=low, 4=backlog
    bead_type: str = "task"  # task, bug, epic, message
    parent_bead_id: Optional[str] = None  # discovered-from / child-of
    external_ref: Optional[str] = None  # link to our spec section or issue
    spec_id: Optional[str] = None
    creation_key: Optional[str] = None  # idempotency: an existing issue with this key is returned


class AddDependencyRequest(BaseModel):
    depends_on: str  # bead ID that must be done first


class NudgeRequest(BaseModel):
    target_bead_id: str
    message: str


# Task store status. Postgres is the source of truth now (always available); kept so the
# agent UI's availability check stays green.
@router.get("/status")
async def beads_status(current_user: User = Depends(get_current_user_or_api_key)):
    """Task store status — Postgres-backed, always available."""
    return {"available": True, "message": "Task store is Postgres."}


# ── Dashboard (Postgres) ──

@router.get("/dashboard")
async def beads_dashboard(
    owner: str, repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Dashboard stats + recent activity from Postgres. Stats count issues by the
    issues.status column; epics are Milestones; releases are Release rows; specs are the
    repo's spec Documents; recent_activity is the issue_events log."""
    repository = _get_repository_or_404(owner, repo, db, current_user)

    issues = db.query(Issue).filter(Issue.repository_id == repository.id).all()
    milestones = db.query(Milestone).filter(Milestone.repository_id == repository.id).all()
    releases = (
        db.query(Release)
        .filter(Release.repository_id == repository.id)
        .order_by(Release.target_date)
        .all()
    )
    # "specs" = documents that actually own spec sections (Document has no doc-type flag,
    # so this excludes plain context-unit docs from the specs panel).
    docs = (
        db.query(Document)
        .filter(
            Document.repository_id == repository.id,
            Document.id.in_(db.query(SpecSection.document_id).distinct()),
        )
        .order_by(Document.created_at.desc())
        .all()
    )
    events = activity_log.get_activity(db, repository_id=repository.id, limit=20)

    def _count(status: str) -> int:
        return sum(1 for i in issues if (i.status or "open") == status)

    return {
        "stats": {
            "total": len(issues),
            "open": _count("open"),
            "in_progress": _count("in_progress"),
            "closed": _count("closed"),
            "blocked": _count("blocked"),
            "epics": len(milestones),
            "releases": len(releases),
        },
        "recent_activity": [{
            "event_type": e.get("event_type"),
            "actor": e.get("actor"),
            "issue_id": e.get("issue_id"),
            "issue_title": e.get("issue_title", ""),
            "comment": e.get("comment"),
            "created_at": str(e.get("created_at", "")),
        } for e in events],
        "specs": [{
            "id": str(d.id),
            "title": d.title,
            "status": d.readiness,
            "locked": bool(d.is_locked),
            "created_at": d.created_at.isoformat() if d.created_at else "",
        } for d in docs],
        "releases": [{
            "id": str(r.id),
            "title": r.name,
            "status": r.state.value if hasattr(r.state, "value") else str(r.state),
            "due_at": r.target_date.isoformat() if r.target_date else "",
            "closed_at": r.released_at.isoformat() if r.released_at else None,
        } for r in releases],
    }


# Create Postgres Issues from a document's spec sections, then notify agents.
@router.post("/sync-sections")
async def sync_sections_to_beads(
    owner: str,
    repo: str,
    data: SyncSectionsRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Create one Postgres Issue per spec section (external_ref = section id), sequentially
    blocked, and dispatch the agent webhook. ACs live on Postgres AcceptanceCriterion — no
    Dolt. Idempotent by external_ref (a section already mirrored is left as-is)."""
    repository = _get_repository_or_404(owner, repo, db, current_user)
    sections = (
        db.query(SpecSection)
        .filter(SpecSection.document_id == data.document_id)
        .order_by(SpecSection.position)
        .all()
    )
    if not sections:
        return {"synced": 0, "message": "No sections found"}

    from ..services.issue_numbering import allocate_issue_number
    next_number = allocate_issue_number(db, repository.id)

    from ..models.reference import issue_document_table

    results = []
    prev_issue = None
    for section in sections:
        section_ref = str(section.id)
        ac_count = (
            db.query(AcceptanceCriterion)
            .filter(AcceptanceCriterion.section_id == section.id)
            .count()
        )
        # Converge with the other creator (documents.generate_issues_from_sections): reuse
        # the section's already-linked issue FIRST (by linked_issue_id, then external_ref),
        # so the "Send to agents" flow (sync-sections then generate-issues) and the standalone
        # generate-issues button never produce two issues for one section.
        issue = None
        if section.linked_issue_id:
            issue = db.get(Issue, section.linked_issue_id)
        if issue is None:
            issue = (
                db.query(Issue)
                .filter(Issue.repository_id == repository.id, Issue.external_ref == section_ref)
                .first()
            )
        if issue is None:
            issue = Issue(
                repository_id=repository.id,
                number=next_number,
                title=section.title,
                body=(section.content or "")[:500],
                state=IssueState.OPEN,
                status="open",
                type="task",
                author_id=current_user.id,
                external_ref=section_ref,
            )
            db.add(issue)
            db.flush()
            next_number += 1
            # Sequential blocking dependency on the previous section's issue.
            if prev_issue is not None:
                issue_graph.add_dependency(db, issue.id, prev_issue.id, created_by=current_user.id)
            status_label = "created"
        else:
            status_label = "already_synced"

        # Link the section to its issue, and the issue to the document (both idempotent) so
        # the close-path section sync, the work-tree, AND the agent-context resolver (which
        # joins issue_document_table) all see the spec for the queued issue.
        if section.linked_issue_id != issue.id:
            section.linked_issue_id = issue.id
        on_doc = db.execute(
            issue_document_table.select().where(
                issue_document_table.c.issue_id == issue.id,
                issue_document_table.c.document_id == section.document_id,
            )
        ).first()
        if not on_doc:
            db.execute(issue_document_table.insert().values(
                issue_id=issue.id, document_id=section.document_id,
            ))

        results.append({
            "section": section.title,
            "bead_id": section_ref,
            "issue_number": issue.number,
            "status": status_label,
            "ac_count": ac_count,
        })
        prev_issue = issue

    db.commit()
    synced_count = len([r for r in results if r["status"] != "failed"])

    # ── Dispatch webhook to notify agents of new work (ACs from Postgres) ──
    dispatch_result = None
    if synced_count > 0:
        from ..models.workspace import Workspace
        workspace = db.query(Workspace).first()
        webhook_url = getattr(workspace, "agent_webhook_url", None) if workspace else None
        webhook_secret = getattr(workspace, "agent_webhook_secret", None) if workspace else None

        if webhook_url:
            from ..services.agent_dispatch import dispatch_batch
            assignments = []
            for section in sections:
                acs = (
                    db.query(AcceptanceCriterion)
                    .filter(AcceptanceCriterion.section_id == section.id)
                    .order_by(AcceptanceCriterion.position)
                    .all()
                )
                assignments.append({
                    "bead_id": str(section.id),
                    "section_title": section.title,
                    "acceptance_criteria": [
                        {
                            "id": str(ac.id),
                            "description": ac.description,
                            "category": ac.category.value if hasattr(ac.category, "value") else str(ac.category),
                            "status": ac.status.value if hasattr(ac.status, "value") else str(ac.status),
                        }
                        for ac in acs
                    ],
                })

            dispatch_result = await dispatch_batch(
                webhook_url=webhook_url,
                beads=assignments,
                context_base_url=f"/api/repos/{owner}/{repo}",
                repo_clone_url=repository.github_url or "",
                webhook_secret=webhook_secret,
            )

    response = {"synced": synced_count, "beads": results}
    if dispatch_result:
        response["agent_dispatch"] = dispatch_result
    return response


# Get agent work queue — Postgres ready-queue with real cross-issue blocking.
@router.get("/queue")
async def get_agent_queue(
    owner: str,
    repo: str,
    release_id: Optional[str] = Query(None, description="Scope the queue to one release (id)"),
    release: Optional[str] = Query(None, description="Scope by release NAME (resolved to id if release_id omitted)"),
    priority: Optional[str] = Query(None, description="Filter by priority: critical|high|normal|low"),
    type: Optional[str] = Query(None, description="Filter by work type: task|bug|feature|epic|chore"),
    include_claimed: bool = Query(False, description="Also list issues claimed by someone else"),
    include_unready: bool = Query(False, description="Also list issues whose linked spec isn't approved + locked"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Get the agent's work queue -- open issues with no still-open blocker, ordered
    by priority then age (services/issue_graph.get_ready_issues). Optionally scoped to a
    release (by id or name) and filtered by priority / work type so an orchestrator can
    target the right slice — the release-centric planning unit.

    Postgres is the single source of truth: real cross-issue dependencies decide
    readiness (an issue stays hidden until every issue that blocks it is closed).
    By default it lists only work the caller can actually claim: issues claimed by someone
    else, and issues whose linked spec isn't approved (agent_ready) + locked, are left out —
    claim would refuse them (423). The caller's own claims stay, flagged ``claimed_by_you``.
    ``include_claimed`` / ``include_unready`` bring the rest back for orchestrators and planners.
    """
    repository = _get_repository_or_404(owner, repo, db, current_user)

    # Resolve release NAME → id (only if an explicit id wasn't given).
    if release and not release_id:
        rel = (db.query(Release)
               .filter(Release.repository_id == repository.id, Release.name == release)
               .first())
        if rel is None:
            return {"source": "postgres", "tasks": []}  # named release doesn't exist → empty
        release_id = str(rel.id)

    ready = issue_graph.get_ready_issues(db, repository.id, release_id=release_id)

    def _val(x):
        return x.value if hasattr(x, "value") else (str(x) if x is not None else None)

    if priority:
        ready = [i for i in ready if _val(i.priority) == priority]
    if type:
        ready = [i for i in ready if _val(getattr(i, "type", None)) == type]

    # Spec readiness per issue (same rule as the claim gate in api/agent.claim_issue).
    from ..models.document import Document, SPEC_CLAIMABLE_READINESS
    from ..models.reference import issue_document_table
    spec_ready: dict = {i.id: True for i in ready}
    if ready:
        rows = (db.query(issue_document_table.c.issue_id, Document.readiness, Document.is_locked)
                .join(Document, Document.id == issue_document_table.c.document_id)
                .filter(issue_document_table.c.issue_id.in_([i.id for i in ready])).all())
        for iid, readiness, locked in rows:
            if (readiness or "draft") not in SPEC_CLAIMABLE_READINESS or not locked:
                spec_ready[iid] = False

    def _claimed_by_other(i) -> bool:
        return bool(i.is_locked and i.locked_by_id and i.locked_by_id != current_user.id)

    # A subtask routed to another agent is reserved for it (agent-readiness M5).
    from ..services import agent_team
    def _reserved(i) -> bool:
        return agent_team.reserved_for_other_agent(i, current_user) is not None

    if not include_claimed:
        ready = [i for i in ready if not _claimed_by_other(i) and not _reserved(i)]
    # Work routed to the caller comes first.
    ready.sort(key=lambda i: 0 if any(a.id == current_user.id for a in (i.assignees or [])) else 1)
    if not include_unready:
        ready = [i for i in ready if spec_ready.get(i.id, True)]

    tasks = [
        {
            "id": iss.external_ref or str(iss.id),
            "bead_id": iss.external_ref,
            "issue_id": str(iss.id),
            "issue_number": iss.number,
            "title": iss.title,
            "content": (iss.body or "")[:200],
            "status": _val(iss.state),
            "priority": _val(iss.priority),
            "type": _val(getattr(iss, "type", None)),
            "position": i,
            "claimed_by_you": bool(iss.is_locked and iss.locked_by_id == current_user.id),
            "claimed_by_other": _claimed_by_other(iss),
            "assigned_to_you": any(a.id == current_user.id for a in (iss.assignees or [])),
            "spec_ready": spec_ready.get(iss.id, True),
        }
        for i, iss in enumerate(ready)
    ]
    return {"source": "postgres", "tasks": tasks}


# Get activity log from Postgres issue_events.
@router.get("/activity")
async def get_activity_log(
    owner: str,
    repo: str,
    bead_id: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Get agent activity log from Postgres (issue_events). Scoped to the repo, or to a
    single issue when ``bead_id`` resolves to one."""
    repository = _get_repository_or_404(owner, repo, db, current_user)
    issue = issue_graph.resolve_issue(db, repository.id, bead_id) if bead_id else None
    if bead_id and issue is not None:
        logs = activity_log.get_activity(db, issue_id=issue.id, limit=limit)
    else:
        logs = activity_log.get_activity(db, repository_id=repository.id, limit=limit)
    return {"source": "postgres", "entries": logs}


# NOTE (P3): POST /beads/sync-status was removed — it resolved a Dolt bead to mirror its
# status onto a spec section; with Dolt gone there is nothing to sync (the close path sets
# section.status='implemented' directly, and section status is driven from Postgres).


# Report blocker
@router.post("/report-blocker")
async def report_blocker(
    owner: str,
    repo: str,
    bead_id: Optional[str] = Query(None),
    section_id: Optional[str] = Query(None),
    issue_number: Optional[int] = Query(None),
    reason: str = Query(default=""),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Agent reports being blocked on a task.

    Legacy endpoint. If the blocker maps to a spec-linked issue, it now performs the
    SAME full rework reversal as /agent/report-blocker (readiness -> needs_rework, spec
    unlock, claim release, durable CHANGES_REQUESTED review on the spec)
    instead of silently marking the bead blocked. Non-spec or un-reroutable beads fall
    back to the lenient mark-blocked behavior."""
    repository = _get_repository_or_404(owner, repo, db, current_user)

    # Resolve the linked Postgres issue from whichever identifier we were given.
    issue = None
    if issue_number is not None:
        issue = db.query(Issue).filter(
            Issue.repository_id == repository.id, Issue.number == issue_number,
        ).first()
    if issue is None and section_id:
        sec = db.query(SpecSection).filter(SpecSection.id == section_id).first()
        if sec and sec.linked_issue_id:
            issue = db.query(Issue).filter(Issue.id == sec.linked_issue_id).first()
    if issue is None and bead_id:
        issue = db.query(Issue).filter(
            Issue.repository_id == repository.id, Issue.external_ref == bead_id,
        ).first()

    # Mark the resolved issue blocked (Postgres board status).
    if issue is not None:
        issue = await lock_issue(db, issue)   # one change at a time on this issue
        from ..services.issue_status import set_status
        set_status(db, issue, "blocked", actor=current_user, note="Blocker reported", record=False)

    # Full rework reversal when this maps to a spec-linked issue in flight.
    rerouted = []
    if issue is not None:
        from .agent import reroute_specs_to_rework
        try:
            rerouted = reroute_specs_to_rework(db, issue, reason, current_user)
        except HTTPException:
            rerouted = []  # illegal transition — fall back to the lenient path below

    # Lenient fallback: reset the section for non-spec / un-reroutable beads.
    if section_id:
        section = db.query(SpecSection).filter(SpecSection.id == section_id).first()
        if section:
            section.status = "not_started"  # Reset to not_started when blocked
            section.assigned_agent = None  # Unassign

    db.commit()

    # Create a notification
    from ..services.notifications import notify_assignment

    await notify_assignment(
        "agent_blocked",
        {
            "agent": {"username": current_user.username},
            "bead_id": bead_id,
            "section_id": section_id,
            "reason": reason,
        },
    )

    return {"status": "blocked", "reason": reason, "specs_rerouted": rerouted}


# Generate API key for agent
@router.post("/api-key")
async def generate_api_key(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Generate an API key for the current user (for agent access)."""
    key = new_api_key()
    set_user_api_key(current_user, key)
    db.commit()
    return {"api_key": key, "username": current_user.username}


# NOTE (P3): GET /beads/mappings was removed — it listed Dolt bead external_ref mappings;
# the live section<->issue link is Issue.external_ref in Postgres (no Dolt to enumerate).


# ── Agent-initiated bead operations ──

@router.post("/create")
async def create_bead(
    owner: str,
    repo: str,
    data: CreateBeadRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
    x_api_key: Optional[str] = Header(None),
):
    """Agent creates a new issue (discovered bug, sub-task, decomposed work) directly in
    Postgres. A parent_bead_id records an inert 'parent' edge (mirrors decompose).
    An X-API-Key request is recorded as agent-created (created_via='agent')."""
    repository = _get_repository_or_404(owner, repo, db, current_user)
    key = (data.creation_key or "").strip()[:80] or None
    if key:
        hit = db.query(Issue).filter(Issue.repository_id == repository.id, Issue.creation_key == key).first()
        if hit is not None:
            return {"bead_id": hit.external_ref or str(hit.id), "issue_id": str(hit.id),
                    "issue_number": hit.number, "title": hit.title, "type": hit.type, "existing": True}
    from ..services.issue_numbering import allocate_issue_number
    next_number = allocate_issue_number(db, repository.id)

    issue = Issue(
        repository_id=repository.id,
        number=next_number,
        title=data.title,
        body=data.description or "",
        state=IssueState.OPEN,
        status="open",
        type=data.bead_type if data.bead_type in ISSUE_TYPES else "task",
        priority=_int_priority_to_enum(data.priority, IssuePriority.NORMAL),
        author_id=current_user.id,
        external_ref=data.external_ref,
        created_via="agent" if x_api_key else "human",
        creation_key=key,
    )
    db.add(issue)
    db.flush()

    if data.parent_bead_id:
        parent = issue_graph.resolve_issue(db, repository.id, data.parent_bead_id)
        if parent is not None and parent.id != issue.id:
            issue_graph.add_dependency(db, issue.id, parent.id, type="parent", created_by=current_user.id)

    activity_log.record_event(
        db, "created", issue=issue, actor=current_user.username, actor_id=current_user.id
    )
    db.commit()
    await _emit_issue_event("issue_created", issue, repository, current_user)

    # Emit notification (best-effort).
    try:
        from ..services.notifications import notify_assignment
        await notify_assignment("bead_created", {
            "bead": {"id": str(issue.id), "title": data.title, "type": issue.type},
            "parent": data.parent_bead_id,
            "actor": {"username": current_user.username},
        })
    except Exception:
        pass

    return {
        "bead_id": issue.external_ref or str(issue.id),
        "issue_id": str(issue.id),
        "issue_number": issue.number,
        "title": data.title,
        "type": issue.type,
        "priority": issue.priority.value if hasattr(issue.priority, "value") else str(issue.priority),
        "parent": data.parent_bead_id,
    }


@router.post("/{bead_id}/dependency")
async def add_bead_dependency(
    owner: str,
    repo: str,
    bead_id: str,
    data: AddDependencyRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Add a dependency — this issue is blocked by another (Postgres edge).

    ``bead_id`` and ``depends_on`` are resolved to Postgres Issues (by external_ref or
    UUID id) and recorded as an ``issue_dependencies`` row.
    """
    repository = _get_repository_or_404(owner, repo, db, current_user)
    issue = issue_graph.resolve_issue(db, repository.id, bead_id)
    blocker = issue_graph.resolve_issue(db, repository.id, data.depends_on)
    if issue is None:
        raise HTTPException(404, f"Issue {bead_id} not found")
    if blocker is None:
        raise HTTPException(404, f"Dependency target {data.depends_on} not found")
    if issue.id == blocker.id:
        raise HTTPException(400, "An issue cannot depend on itself")
    try:
        issue_graph.add_dependency(db, issue.id, blocker.id, created_by=current_user.id)
    except ValueError as exc:
        # e.g. the edge would create a dependency cycle.
        raise HTTPException(400, str(exc))
    db.commit()
    return {"status": "dependency_added", "bead_id": bead_id, "depends_on": data.depends_on}


@router.get("/{bead_id}")
async def get_bead(
    owner: str,
    repo: str,
    bead_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Get full details of an issue (by bead-id/external_ref or UUID) including its
    dependencies and activity — Postgres-only."""
    repository = _get_repository_or_404(owner, repo, db, current_user)
    issue = issue_graph.resolve_issue(db, repository.id, bead_id)
    if issue is None:
        raise HTTPException(404, f"Issue {bead_id} not found")

    bead = {
        "id": issue.external_ref or str(issue.id),
        "issue_id": str(issue.id),
        "issue_number": issue.number,
        "title": issue.title,
        "description": issue.body,
        "status": issue.status,
        "state": issue.state.value if hasattr(issue.state, "value") else str(issue.state),
        "issue_type": issue.type,
        "priority": issue.priority.value if hasattr(issue.priority, "value") else str(issue.priority),
        "external_ref": issue.external_ref,
        "created_at": issue.created_at.isoformat() if issue.created_at else "",
        "closed_at": issue.closed_at.isoformat() if issue.closed_at else None,
    }
    return {
        "bead": bead,
        "dependencies": issue_graph.get_dependencies(db, issue.id),
        "activity": activity_log.get_activity(db, issue_id=issue.id, limit=20),
    }


@router.patch("/{bead_id}")
async def update_bead(
    owner: str,
    repo: str,
    bead_id: str,
    status: Optional[str] = None,
    assignee: Optional[str] = None,
    priority: Optional[int] = None,
    reason: str = "",
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Update a bead's status, assignee, or priority.

    Back-door enforcement (F16): a status change to a close state ('closed'/'done')
    is the SAME back door as POST /beads/{id}/close, so it runs through the shared
    gated close path — a spec-linked bead cannot be closed here while any acceptance
    criterion is unmet/unevidenced. Constraining ``status`` to the known bead set
    also prevents sneaking work closed under an unvalidated free-text status.
    """
    # Validate status up front so a typo or a novel free-text value can never reach
    # the Dolt write (and so 'closed' is the only door into the close path).
    if status is not None and status not in _BEAD_STATUSES:
        raise HTTPException(
            400,
            f"Invalid status '{status}'. Allowed: {', '.join(sorted(_BEAD_STATUSES))}",
        )

    # Closing via PATCH funnels through the same gated close logic as the close
    # route. This blocks (409) before any Dolt write when ACs are unsatisfied, and
    # also handles closed_at, the 'closed' event, readiness advance, and section
    # sync — so the two close doors are behaviourally identical.
    if status in _BEAD_CLOSE_STATUSES:
        repository = _get_repository_or_404(owner, repo, db, current_user)
        _before = issue_graph.resolve_issue(db, repository.id, bead_id)
        if _before is not None:
            _before = await lock_issue(db, _before)   # one change at a time on this issue
        _old_state = str(_before.state.value) if _before is not None and _before.state is not None else None
        # Raises 409 (before any Dolt write) if the AC-at-close gate blocks.
        _gate_and_close_bead(
            db, repository, bead_id, actor=current_user.username, reason=reason, user=current_user
        )
        _closed = issue_graph.resolve_issue(db, repository.id, bead_id)
        if _closed is not None and _old_state != "closed":
            await _emit_issue_event("issue_closed", _closed, repository, current_user, old_state=_old_state)
        # Apply any non-status updates (assignee/priority) alongside the close, on Postgres.
        side_updates = {}
        if assignee or priority is not None:
            side_issue = issue_graph.resolve_issue(db, repository.id, bead_id)
            if side_issue is not None:
                if priority is not None:
                    side_issue.priority = _int_priority_to_enum(priority, side_issue.priority)
                    side_updates["priority"] = str(priority)
                if assignee:
                    assignee_user = db.query(User).filter(User.username == assignee).first()
                    if assignee_user is not None:
                        side_issue.assignees = [assignee_user]
                    side_updates["assignee"] = assignee
                    activity_log.record_event(
                        db, "assigned", issue=side_issue, bead_ref=bead_id,
                        actor=current_user.username, new_value=assignee,
                        comment=f"Assigned to {assignee}",
                    )
                db.commit()
        return {
            "status": "updated",
            "bead_id": bead_id,
            "updates": {"status": "closed", **side_updates},
        }

    if not (status or assignee or priority is not None):
        raise HTTPException(400, "No updates provided")

    # Non-close update on Postgres: status -> issues.status, priority -> Issue.priority,
    # assignee (username) -> the issue's sole assignee. status was validated above.
    repository = _get_repository_or_404(owner, repo, db, current_user)
    pg_issue = issue_graph.resolve_issue(db, repository.id, bead_id)
    if pg_issue is None:
        raise HTTPException(404, f"Issue {bead_id} not found")
    pg_issue = await lock_issue(db, pg_issue)   # one change at a time on this issue

    applied = {}
    old_status = pg_issue.status
    if status:
        # Keep status consistent with the canonical state axis: moving a CLOSED issue back
        # to 'open' is a reopen (mirrors claim_issue) — flip state + clear closed_at too.
        if status == "open" and pg_issue.state == IssueState.CLOSED:
            pg_issue.state = IssueState.OPEN
            pg_issue.closed_at = None
        from ..services.issue_status import set_status, source_of
        set_status(db, pg_issue, status, actor=current_user, source=source_of(current_user, chosen=True),
                   record=False, force=True)
        applied["status"] = status
    if priority is not None:
        pg_issue.priority = _int_priority_to_enum(priority, pg_issue.priority)
        applied["priority"] = str(priority)
    if assignee:
        assignee_user = db.query(User).filter(User.username == assignee).first()
        if assignee_user is not None:
            pg_issue.assignees = [assignee_user]
        applied["assignee"] = assignee

    if status:
        activity_log.record_event(
            db, "status_changed", issue=pg_issue, actor=current_user.username,
            actor_id=current_user.id, old_value=old_status, new_value=status,
        )
    if assignee:
        activity_log.record_event(
            db, "assigned", issue=pg_issue, actor=current_user.username,
            actor_id=current_user.id, new_value=assignee, comment=f"Assigned to {assignee}",
        )
    db.commit()

    return {"status": "updated", "bead_id": bead_id, "updates": applied}


@router.post("/{bead_id}/close")
async def close_bead(
    owner: str,
    repo: str,
    bead_id: str,
    reason: str = "",
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Close a bead with a reason. Also updates linked spec section if exists.

    Back-door enforcement (F16): if this bead mirrors a Postgres Issue that is
    linked to a spec with acceptance criteria, the same AC-at-close gate that
    guards the REST close path runs here too. A spec-linked bead cannot be closed
    via Dolt until every acceptance criterion is met-with-evidence (or waived).
    Non-spec beads (no Postgres mirror, or no linked spec) stay freely closeable.

    Delegates to the shared ``_gate_and_close_bead`` helper so this route and the
    PATCH-status close door are guaranteed to enforce identical invariants.
    """
    repository = _get_repository_or_404(owner, repo, db, current_user)
    before = issue_graph.resolve_issue(db, repository.id, bead_id)
    if before is not None:
        before = await lock_issue(db, before)   # one change at a time on this issue
    old_state = str(before.state.value) if before is not None and before.state is not None else None
    result = _gate_and_close_bead(
        db, repository, bead_id, actor=current_user.username, reason=reason, user=current_user
    )
    issue = issue_graph.resolve_issue(db, repository.id, bead_id)
    if issue is not None and old_state != "closed":
        await _emit_issue_event("issue_closed", issue, repository, current_user, old_state=old_state)
    return result


class DecomposeRequest(BaseModel):
    subtasks: list[dict]


@router.post("/{bead_id}/decompose")
async def decompose_bead(
    owner: str,
    repo: str,
    bead_id: str,
    data: DecomposeRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Agent decomposes an issue into sub-tasks — Postgres Issue rows + a sequential
    ``issue_dependencies`` chain (each child blocked by the previous one).

    subtasks: [{"title": "...", "description": "...", "priority": 2}, ...]
    Children inherit the parent's milestone so they roll up under the same epic.
    """
    repository = _get_repository_or_404(owner, repo, db, current_user)
    parent = issue_graph.resolve_issue(db, repository.id, bead_id)
    if parent is None:
        raise HTTPException(404, f"Issue {bead_id} not found")

    # Next issue number for this repo (same pattern as the sync mirror).
    from ..services.issue_numbering import allocate_issue_number
    next_number = allocate_issue_number(db, repository.id)

    created = []
    prev_issue = None
    for i, task in enumerate(data.subtasks):
        child = Issue(
            repository_id=repository.id,
            number=next_number,
            title=task.get("title") or f"Subtask {i + 1}",
            body=task.get("description", ""),
            state=IssueState.OPEN,
            priority=_int_priority_to_enum(task.get("priority"), parent.priority),
            author_id=current_user.id,
            milestone_id=parent.milestone_id,
        )
        db.add(child)
        db.flush()
        next_number += 1
        # Hierarchy: a 'parent' edge records the parent->child relationship the old
        # dotted bead ids used to encode. It's inert for the ready-queue (which only
        # considers 'blocks' edges) but lets a future Postgres work-tree reconstruct it.
        issue_graph.add_dependency(
            db, child.id, parent.id, type="parent", created_by=current_user.id
        )
        # Sequential dependency: each child is blocked by the previous one.
        if prev_issue is not None:
            issue_graph.add_dependency(
                db, child.id, prev_issue.id, created_by=current_user.id
            )
        activity_log.record_event(
            db, "created", issue=child, actor=current_user.username,
            actor_id=current_user.id,
            comment=f"Decomposed from {parent.external_ref or parent.number}",
        )
        created.append(
            {"issue_id": str(child.id), "issue_number": child.number, "title": child.title}
        )
        prev_issue = child

    db.commit()
    return {
        "parent_bead_id": bead_id,
        "parent_issue_id": str(parent.id),
        "subtasks_created": len(created),
        "subtasks": created,
        "errors": [],
    }
