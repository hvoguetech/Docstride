"""Agent Context API — single endpoint for full task context, claim issues, update sections."""

import logging
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from typing import Optional
from sqlalchemy.orm import Session
from sqlalchemy import func

from ..core.database import get_db
from ..core.access import ensure_repo_access
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..models.user import User
from ..models.repository import Repository
from ..models.issue import Issue, issue_assignee_table
from ..models.document import (
    Document,
    DocumentComment,
    DocumentReview,
    SpecSection,
    AcceptanceCriterion,
    ReviewStatus,
    SPEC_READINESS_TRANSITIONS,
)
from ..models.linked_pr import LinkedPullRequest
from ..models.gate import TransitionGate
from ..models.reference import issue_document_table
from ..rbac.enforcer import check_permission, get_user_roles

logger = logging.getLogger(__name__)

VALID_SECTION_STATUSES = ["not_started", "in_progress", "implemented", "reviewed"]


class ClaimIssueRequest(BaseModel):
    agent_name: Optional[str] = None  # optional agent identifier
    # Telemetry / run correlation (nhi.2) — supplied by the agent / capture hook.
    session_id: Optional[str] = None
    model: Optional[str] = None
    git_branch: Optional[str] = None
    git_commit: Optional[str] = None
    cwd: Optional[str] = None


class UpdateSectionStatusRequest(BaseModel):
    status: str = Field(..., description="One of: not_started, in_progress, implemented, reviewed")
    linked_pr_url: Optional[str] = None


class ReportBlockerRequest(BaseModel):
    reason: str = Field(..., description="Why the spec is inadequate — bounced back to the PM")

router = APIRouter()


def get_repository_or_404(owner: str, repo: str, db: Session, current_user: User) -> Repository:
    """Get repository and check permissions."""
    repository = db.query(Repository)\
        .join(User, Repository.owner_id == User.id)\
        .filter(User.username == owner, Repository.name == repo)\
        .first()

    if not repository:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Repository not found"
        )

    ensure_repo_access(repository, current_user, db)

    return repository


@router.get("/context")
async def get_agent_context(
    owner: str,
    repo: str,
    issue_number: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Get full context for an agent working on an issue. One API call = everything."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    # Get the issue
    issue = db.query(Issue).filter(
        Issue.repository_id == repository.id,
        Issue.number == issue_number,
    ).first()
    if not issue:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Issue not found"
        )

    # Get linked documents with their sections
    docs = db.query(Document).join(issue_document_table).filter(
        issue_document_table.c.issue_id == issue.id,
    ).all()

    spec_data = []
    for doc in docs:
        # Get sections for this document
        sections = db.query(SpecSection).filter(
            SpecSection.document_id == doc.id,
        ).order_by(SpecSection.position).all()

        # Get comments and ACs for each section
        section_data = []
        for sec in sections:
            comments = db.query(DocumentComment).filter(
                DocumentComment.document_id == doc.id,
                DocumentComment.section_ref == sec.title,
                DocumentComment.resolved == False,
            ).all()

            # Get acceptance criteria for this section
            criteria = db.query(AcceptanceCriterion).filter(
                AcceptanceCriterion.section_id == sec.id,
            ).order_by(AcceptanceCriterion.position).all()

            section_data.append({
                "id": str(sec.id),
                "title": sec.title,
                "content": sec.content,
                "status": sec.status,
                "assigned_agent": sec.assigned_agent,
                "linked_issue_id": str(sec.linked_issue_id) if sec.linked_issue_id else None,
                "linked_pr_url": sec.linked_pr_url,
                "feedback": [{
                    "from": c.author.username if c.author else "unknown",
                    "comment": c.body,
                    "resolved": c.resolved,
                    "section_ref": c.section_ref,
                } for c in comments],
                "acceptance_criteria": [{
                    "id": str(ac.id),
                    "description": ac.description,
                    "category": ac.category.value if hasattr(ac.category, "value") else str(ac.category),
                    "status": ac.status.value if hasattr(ac.status, "value") else str(ac.status),
                    "evidence": ac.evidence,
                } for ac in criteria],
            })

        # Get all unresolved comments on this doc
        all_feedback = db.query(DocumentComment).filter(
            DocumentComment.document_id == doc.id,
            DocumentComment.resolved == False,
        ).all()

        # Get reviews
        reviews = db.query(DocumentReview).filter(
            DocumentReview.document_id == doc.id,
        ).order_by(DocumentReview.created_at.desc()).all()

        spec_data.append({
            "id": str(doc.id),
            "title": doc.title,
            "is_locked": doc.is_locked,
            "review_status": doc.review_status,
            "sections": section_data,
            "unresolved_feedback": [{
                "from": c.author.username if c.author else "unknown",
                "comment": c.body,
                "section_ref": c.section_ref,
            } for c in all_feedback],
            "reviews": [{
                "reviewer": r.reviewer.username if r.reviewer else "unknown",
                "status": str(r.status.value) if hasattr(r.status, 'value') else str(r.status),
                "body": r.body,
            } for r in reviews[:5]],
        })

    # Get linked PRs
    linked_prs = db.query(LinkedPullRequest).filter(
        LinkedPullRequest.issue_id == issue.id,
    ).all()

    # Get related issues (same milestone or same labels)
    related = []
    if issue.milestone_id:
        siblings = db.query(Issue).filter(
            Issue.milestone_id == issue.milestone_id,
            Issue.id != issue.id,
        ).limit(10).all()
        related = [{
            "number": i.number,
            "title": i.title,
            "state": str(i.state.value) if hasattr(i.state, 'value') else str(i.state),
        } for i in siblings]

    # Get transition constraints
    gates = db.query(TransitionGate).filter(
        TransitionGate.repository_id == repository.id,
        TransitionGate.enabled == True,
    ).all()
    constraints = []
    for gate in gates:
        for cond in (gate.conditions or []):
            constraints.append(
                f"{gate.name}: {cond.get('type', '')} required for {gate.from_state}\u2192{gate.to_state}"
            )

    # Find linked beads for this issue
    from ..services.beads import beads_service
    beads_info = []
    for sec in db.query(SpecSection).filter(SpecSection.linked_issue_id == issue.id).all():
        bead = beads_service.find_by_external_ref(str(sec.id))
        if bead:
            beads_info.append({
                "bead_id": bead.get("id"),
                "title": bead.get("title"),
                "status": bead.get("status"),
                "type": bead.get("issue_type"),
            })
    # Also try finding by issue ID
    bead_by_issue = beads_service.find_by_external_ref(str(issue.id))
    if bead_by_issue:
        beads_info.append({
            "bead_id": bead_by_issue.get("id"),
            "title": bead_by_issue.get("title"),
            "status": bead_by_issue.get("status"),
            "type": bead_by_issue.get("issue_type"),
        })

    # Budgeted, ranked context window (Phase 1 retrieval contract). The task itself is
    # pinned; the rest of the window is filled with the most relevant, current,
    # authoritative document chunks that fit the token budget.
    from ..services import context_assembly
    context_window = context_assembly.assemble(
        db,
        repository_id=repository.id,
        workspace_id=repository.workspace_id,
        query=f"{issue.title}\n{issue.body or ''}",
        budget_tokens=6000,
        pinned=[{"title": f"Task #{issue.number}: {issue.title}", "content": issue.body or issue.title or ""}],
    )

    return {
        "task": {
            "id": str(issue.id),
            "number": issue.number,
            "title": issue.title,
            "body": issue.body,
            "state": str(issue.state.value) if hasattr(issue.state, 'value') else str(issue.state),
            "priority": str(issue.priority.value) if hasattr(issue.priority, 'value') else str(issue.priority),
            "labels": [l.name for l in issue.labels] if issue.labels else [],
            "assignees": [a.username for a in issue.assignees] if issue.assignees else [],
        },
        "specs": spec_data,
        "beads": beads_info,
        "linked_prs": [{
            "number": pr.github_pr_number,
            "title": pr.title,
            "state": pr.state,
            "url": pr.github_pr_url,
            "branch": pr.branch,
        } for pr in linked_prs],
        "related_issues": related,
        "constraints": constraints,
        "context_window": context_window,
        "agent_instructions": {
            "planning": "Read the spec sections and their acceptance criteria above. Use `bd create --parent <bead_id> -p <priority>` to decompose into subtasks. Use `bd dep add <child> <parent>` for ordering. Run `bd ready` to find unblocked work.",
            "working": "Run `bd update <id> --claim` to claim a task. Write code, write tests that verify each acceptance criterion. Use `bd close <id> --reason='description'` when done.",
            "acceptance": "For each acceptance criterion: write a test or gather evidence, then call POST /agent/update-ac-status with ac_id, status='met', and evidence (PR URL or test file path). All ACs must be met before closing.",
            "blocked": "If the spec is inadequate, call POST /agent/report-blocker with issue_number and reason. This reverses each in-flight spec to needs_rework, unlocks it for the PM, releases your claim, and records the reason so it shows up in rework diagnostics.",
            "review": "After implementing, call POST /documents/{doc_id}/request-review to get human feedback.",
            "close_gate": "Before closing a bead, call GET /agent/pre-close-check. It will block if: spec is stale, parent unlocked, or any AC is not met / missing evidence.",
        },
    }


@router.get("/work-tree")
async def get_work_tree(
    owner: str,
    repo: str,
    issue_number: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Get the Beads work tree for an issue — shows agent's decomposed tasks, dependencies, activity."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    issue = db.query(Issue).filter(
        Issue.repository_id == repository.id,
        Issue.number == issue_number,
    ).first()
    if not issue:
        raise HTTPException(status_code=404, detail="Issue not found")

    from ..services.beads import beads_service, dolt_query

    # Find beads linked to this issue (via external_ref matching section IDs or issue ID)
    section_ids = [str(s.id) for s in db.query(SpecSection).filter(
        SpecSection.linked_issue_id == issue.id
    ).all()]

    # Also check by issue ID directly
    search_refs = section_ids + [str(issue.id)]

    root_beads = []
    for ref in search_refs:
        bead = beads_service.find_by_external_ref(ref)
        if bead and bead.get("id") not in [b.get("id") for b in root_beads]:
            root_beads.append(bead)

    # Also search by title match as fallback
    if not root_beads:
        all_beads = beads_service.list_all()
        for b in all_beads:
            if issue.title and issue.title.lower() in (b.get("title", "")).lower():
                root_beads.append(b)

    # For each root bead, get its children via hierarchical IDs
    visited = set()

    def build_tree(bead_id: str, depth: int = 0) -> dict:
        if bead_id in visited or depth > 5:
            return None
        visited.add(bead_id)

        bead = beads_service.get_bead(bead_id)
        if not bead:
            return None

        # Find direct children via hierarchical IDs (parent.1, parent.2 — not parent.1.1)
        children_rows = dolt_query(
            "SELECT id as issue_id FROM issues WHERE id LIKE :prefix AND id NOT LIKE :deeper",
            {"prefix": bead_id + ".%", "deeper": bead_id + ".%.%"}
        )
        children = []
        if depth < 5:  # prevent infinite recursion
            for row in children_rows:
                child_tree = build_tree(row["issue_id"], depth + 1)
                if child_tree:
                    children.append(child_tree)

        # Get activity for this bead
        activity = beads_service.get_activity_log(bead_id=bead_id, limit=10)

        return {
            "id": bead.get("id"),
            "title": bead.get("title"),
            "status": bead.get("status"),
            "assignee": bead.get("assignee"),
            "priority": bead.get("priority"),
            "created_at": str(bead.get("created_at", "")),
            "closed_at": str(bead.get("closed_at", "")) if bead.get("closed_at") else None,
            "close_reason": bead.get("close_reason"),
            "external_ref": bead.get("external_ref"),
            "children": children,
            "activity": [{
                "event_type": e.get("event_type"),
                "actor": e.get("actor"),
                "old_value": e.get("old_value"),
                "new_value": e.get("new_value"),
                "comment": e.get("comment"),
                "created_at": str(e.get("created_at", "")),
            } for e in activity],
        }

    tree = []
    for root in root_beads:
        node = build_tree(root["id"])
        if node:
            tree.append(node)

    # Get all activity across all beads for this issue
    all_bead_ids = []
    def collect_ids(node):
        if node:
            all_bead_ids.append(node["id"])
            for c in node.get("children", []):
                collect_ids(c)
    for t in tree:
        collect_ids(t)

    all_activity = []
    for bid in all_bead_ids:
        all_activity.extend(beads_service.get_activity_log(bead_id=bid, limit=50))
    all_activity.sort(key=lambda x: str(x.get("created_at", "")), reverse=True)

    return {
        "issue_number": issue.number,
        "issue_title": issue.title,
        "tree": tree,
        "total_beads": len(all_bead_ids),
        "activity": [{
            "bead_id": e.get("issue_id"),
            "bead_title": e.get("issue_title"),
            "event_type": e.get("event_type"),
            "actor": e.get("actor"),
            "comment": e.get("comment"),
            "created_at": str(e.get("created_at", "")),
        } for e in all_activity[:30]],
    }


# ── Spec Transaction Endpoints ──
# All endpoints validate repository access via get_repository_or_404.


def _verify_repo_access(owner: str, repo: str, db: Session, current_user: User) -> Repository:
    """Verify the user has access to the repository for spec transaction operations."""
    return get_repository_or_404(owner, repo, db, current_user)


@router.post("/snapshot")
async def take_snapshot(
    owner: str,
    repo: str,
    bead_id: str,
    agent_name: str = "agent",
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Agent takes a snapshot of the spec before starting work.
    Records which version of the spec the agent is working against."""
    _verify_repo_access(owner, repo, db, current_user)
    from ..services.spec_transactions import spec_tx
    return spec_tx.snapshot_for_agent(bead_id, agent_name or current_user.username)


@router.get("/check-stale")
async def check_stale(
    owner: str,
    repo: str,
    bead_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Check if the spec has changed since the agent took their snapshot.
    Returns stale=true if the spec was modified after the agent started working."""
    _verify_repo_access(owner, repo, db, current_user)
    from ..services.spec_transactions import spec_tx
    return spec_tx.check_stale(bead_id)


@router.post("/lock-section")
async def lock_section(
    owner: str,
    repo: str,
    section_bead_id: str,
    agent_name: str = "agent",
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Lock a specific section for an agent. Other sections remain editable."""
    _verify_repo_access(owner, repo, db, current_user)
    from ..services.spec_transactions import spec_tx
    return spec_tx.lock_section(section_bead_id, agent_name or current_user.username)


@router.post("/unlock-section")
async def unlock_section(
    owner: str,
    repo: str,
    section_bead_id: str,
    agent_name: str = "agent",
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Unlock a section after agent finishes or abandons work."""
    _verify_repo_access(owner, repo, db, current_user)
    from ..services.spec_transactions import spec_tx
    return spec_tx.unlock_section(section_bead_id, agent_name or current_user.username)


@router.get("/pre-close-check")
async def pre_close_check(
    owner: str,
    repo: str,
    bead_id: str,
    require_spec_locked: bool = True,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Gate check before closing a bead. Verifies spec isn't stale.
    Set require_spec_locked=false to skip the parent-locked check."""
    _verify_repo_access(owner, repo, db, current_user)
    from ..services.spec_transactions import spec_tx
    return spec_tx.pre_close_check(bead_id, require_spec_locked=require_spec_locked)


@router.get("/section-locks")
async def get_section_locks(
    owner: str,
    repo: str,
    spec_bead_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Get all section lock statuses for a spec. Shows who's working on what."""
    _verify_repo_access(owner, repo, db, current_user)
    from ..services.spec_transactions import spec_tx
    return spec_tx.get_section_locks(spec_bead_id)


@router.post("/reconcile")
async def reconcile_snapshot(
    owner: str,
    repo: str,
    bead_id: str,
    agent_name: str = "agent",
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Agent acknowledges spec changes and takes a fresh snapshot.
    Call this after check-stale returns stale=True and agent has re-read the spec."""
    _verify_repo_access(owner, repo, db, current_user)
    from ..services.spec_transactions import spec_tx
    return spec_tx.reconcile(bead_id, agent_name or current_user.username)


@router.post("/force-unlock-section")
async def force_unlock_section(
    owner: str,
    repo: str,
    section_bead_id: str,
    reason: str = "",
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Admin/owner force-unlock a section regardless of who holds it.
    Requires owner or admin role on the repository's workspace."""
    repository = _verify_repo_access(owner, repo, db, current_user)

    # RBAC: only owner or admin can force-unlock. Roles are keyed by the repository's
    # real workspace slug (same source ensure_repo_access uses), NOT the owner username.
    from ..models.workspace import Workspace
    workspace = db.query(Workspace).filter(Workspace.id == repository.workspace_id).first()
    workspace_slug = workspace.slug if workspace else None

    user_roles = get_user_roles(current_user.username, workspace_slug) if workspace_slug else []
    if not any(r in ("owner", "admin") for r in user_roles):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only owners and admins can force-unlock sections",
        )

    from ..services.spec_transactions import spec_tx
    return spec_tx.force_unlock_section(section_bead_id, reason=reason)


@router.post("/claim-issue")
async def claim_issue(
    owner: str,
    repo: str,
    issue_number: int,
    data: ClaimIssueRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Agent claims an issue — assigns itself and sets state to in_progress."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    issue = db.query(Issue).filter(
        Issue.repository_id == repository.id,
        Issue.number == issue_number,
    ).first()
    if not issue:
        raise HTTPException(status_code=404, detail="Issue not found")

    # Issue lock: cannot claim an issue another user/agent is actively working.
    if issue.is_locked and issue.locked_by_id and issue.locked_by_id != current_user.id:
        holder = issue.locked_by.username if issue.locked_by else "another user"
        raise HTTPException(status_code=423, detail=f"Issue is locked by {holder}")

    # Spec readiness gate (F13): if this issue is spec-driven (has linked spec docs),
    # an agent may only claim it once EVERY linked spec is agent_ready AND locked.
    # Issues with no linked spec are not spec-gated and remain freely claimable.
    linked_docs = db.query(Document).join(issue_document_table).filter(
        issue_document_table.c.issue_id == issue.id
    ).all()
    if linked_docs:
        not_ready = [d for d in linked_docs if (d.readiness or "draft") != "agent_ready"]
        unlocked = [d for d in linked_docs if not d.is_locked]
        if not_ready or unlocked:
            problems = []
            if not_ready:
                problems.append(
                    "not agent_ready: "
                    + ", ".join(f"{d.title} ({d.readiness or 'draft'})" for d in not_ready[:3])
                )
            if unlocked:
                problems.append("not locked: " + ", ".join(d.title for d in unlocked[:3]))
            raise HTTPException(
                status_code=423,
                detail="Spec gate: cannot claim — spec must be approved (agent_ready) and locked. "
                + "; ".join(problems),
            )

    # Assign the current user (agent) to the issue
    existing = db.execute(
        issue_assignee_table.select().where(
            issue_assignee_table.c.issue_id == issue.id,
            issue_assignee_table.c.assignee_id == current_user.id,
        )
    ).first()
    if not existing:
        db.execute(issue_assignee_table.insert().values(
            issue_id=issue.id, assignee_id=current_user.id,
        ))

    # Set state to open if not already
    if str(issue.state.value if hasattr(issue.state, 'value') else issue.state) == "closed":
        issue.state = "open"

    # Auto-lock the issue to this agent for the duration of the work.
    issue.is_locked = True
    issue.locked_by_id = current_user.id
    issue.locked_at = func.now()
    issue.lock_reason = f"Claimed by {data.agent_name or current_user.username}"

    # If there are linked spec sections, assign the agent name to them
    if data.agent_name:
        sections = db.query(SpecSection).join(
            issue_document_table, SpecSection.document_id == issue_document_table.c.document_id
        ).filter(
            issue_document_table.c.issue_id == issue.id,
            SpecSection.linked_issue_id == issue.id,
        ).all()
        for section in sections:
            section.assigned_agent = data.agent_name
            if section.status == "not_started":
                section.status = "in_progress"

    # Advance readiness lifecycle (transition #5: agent_ready -> in_progress).
    # The spec gate above guarantees every linked doc is agent_ready + locked; move
    # each into in_progress so the readiness state reflects that an agent is working.
    for doc in linked_docs:
        if (doc.readiness or "draft") == "agent_ready" and \
                "in_progress" in SPEC_READINESS_TRANSITIONS.get("agent_ready", set()):
            doc.readiness = "in_progress"

    # Telemetry (nhi.2): open/attach the agent run for this session and bind it to
    # the bead/issue being claimed. Idempotent per session_id; multi-bead sessions
    # accumulate RunBead links. This is what makes agent runs persist to Postgres.
    from ..services import run_lifecycle
    run = run_lifecycle.open_run(
        db,
        session_id=data.session_id,
        agent_user_id=current_user.id,
        agent_name=data.agent_name or current_user.username,
        model=data.model,
        git_branch=data.git_branch,
        git_commit=data.git_commit,
        cwd=data.cwd,
    )
    run_lifecycle.bind_bead(db, run, issue=issue)
    run_id = str(run.id)

    db.commit()

    # Surface the newly-claimed run on the live fleet view (nhi.12). Best-effort.
    from ..services import run_stream
    try:
        run_stream.publish_fleet({
            "type": "run_opened",
            "run_id": run_id,
            "agent_name": data.agent_name or current_user.username,
            "issue_number": issue.number,
        })
    except Exception:  # pragma: no cover - streaming is non-critical
        logger.debug("fleet run_opened publish skipped for run %s", run_id)

    return {
        "status": "claimed",
        "issue_number": issue.number,
        "assigned_to": current_user.username,
        "agent_name": data.agent_name,
        "locked": True,
        "locked_by": current_user.username,
        "run_id": run_id,
    }


def reroute_specs_to_rework(db: Session, issue: Issue, reason: str, actor: User) -> list:
    """The real blocker reversal, shared by every blocker entry point so an agent can
    never land on a path that silently skips it.

    Reroutes each in-flight linked spec (in_progress / agent_ready) to needs_rework,
    unlocks the spec content for the PM, releases the issue claim-lock, durably records
    a CHANGES_REQUESTED review (which feeds the rework diagnostics), and emits a
    best-effort bead audit event. Returns the rerouted document ids ([] if there was
    nothing in flight to bounce). Does NOT commit — the caller owns the transaction.
    """
    linked_docs = db.query(Document).join(issue_document_table).filter(
        issue_document_table.c.issue_id == issue.id
    ).all()
    to_reroute = [d for d in linked_docs if (d.readiness or "draft") in ("in_progress", "agent_ready")]
    if not to_reroute:
        return []

    rerouted_ids = []
    for doc in to_reroute:
        current_readiness = doc.readiness or "draft"
        # Validate the move against the readiness state machine before applying.
        if "needs_rework" not in SPEC_READINESS_TRANSITIONS.get(current_readiness, set()):
            raise HTTPException(
                status_code=409,
                detail=f"Cannot transition spec '{doc.title}' from '{current_readiness}' "
                       f"to 'needs_rework'",
            )
        doc.readiness = "needs_rework"
        # Unlock the spec content so the PM can edit again.
        doc.is_locked = False
        doc.locked_by_id = None
        doc.locked_at = None
        doc.lock_reason = None

        # Durably record the blocker reason against this spec as a review.
        db.add(DocumentReview(
            status=ReviewStatus.CHANGES_REQUESTED,
            body=reason,
            reviewer_id=actor.id,
            requested_by_id=actor.id,
            document_id=doc.id,
            issue_id=issue.id,
        ))
        rerouted_ids.append(str(doc.id))

    # Release the issue claim-lock.
    issue.is_locked = False
    issue.locked_by_id = None
    issue.locked_at = None
    issue.lock_reason = None

    # Best-effort audit event on any linked bead (by section ids or the issue id),
    # mirroring how claim/context code resolves beads.
    from ..services.beads import beads_service, emit_event
    section_ids = [str(s.id) for s in db.query(SpecSection).filter(
        SpecSection.linked_issue_id == issue.id
    ).all()]
    seen_beads = set()
    for ref in section_ids + [str(issue.id)]:
        bead = beads_service.find_by_external_ref(ref)
        if bead and bead.get("id") and bead["id"] not in seen_beads:
            seen_beads.add(bead["id"])
            emit_event(
                bead["id"], "blocker_reported", actor=actor.username,
                old_value="in_progress", new_value="needs_rework",
                comment=f"Spec rerouted to needs_rework by agent. Reason: {reason}",
            )

    return rerouted_ids


@router.post("/report-blocker")
async def report_blocker(
    owner: str,
    repo: str,
    issue_number: int,
    data: ReportBlockerRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Agent reports the spec is inadequate (transition #6: in_progress -> needs_rework).

    This is an EXECUTION action — the agent's voice flagging a bad spec — so it is
    agent-allowed. It releases the issue claim-lock, unlocks the spec content for the
    PM, reroutes each in-flight spec to needs_rework, and durably records the reason.
    """
    repository = get_repository_or_404(owner, repo, db, current_user)

    issue = db.query(Issue).filter(
        Issue.repository_id == repository.id,
        Issue.number == issue_number,
    ).first()
    if not issue:
        raise HTTPException(status_code=404, detail="Issue not found")

    rerouted_ids = reroute_specs_to_rework(db, issue, data.reason, current_user)
    if not rerouted_ids:
        raise HTTPException(
            status_code=409,
            detail="Nothing to bounce: no linked spec is in_progress or agent_ready",
        )

    db.commit()

    return {
        "status": "blocked",
        "issue_number": issue.number,
        "specs_rerouted": rerouted_ids,
        "reason": data.reason,
    }


@router.patch("/sections/{section_id}/status")
async def update_section_status(
    owner: str,
    repo: str,
    section_id: str,
    data: UpdateSectionStatusRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Update a spec section's status with validation."""
    get_repository_or_404(owner, repo, db, current_user)

    if data.status not in VALID_SECTION_STATUSES:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid status '{data.status}'. Must be one of: {VALID_SECTION_STATUSES}",
        )

    section = db.query(SpecSection).filter(SpecSection.id == section_id).first()
    if not section:
        raise HTTPException(status_code=404, detail="Section not found")

    # Validate status transitions
    valid_transitions = {
        "not_started": ["in_progress"],
        "in_progress": ["implemented", "not_started"],
        "implemented": ["reviewed", "in_progress"],
        "reviewed": ["in_progress"],  # can revert if issues found
    }
    current = section.status
    if current in valid_transitions and data.status not in valid_transitions[current]:
        raise HTTPException(
            status_code=409,
            detail=f"Cannot transition from '{current}' to '{data.status}'. Valid transitions: {valid_transitions[current]}",
        )

    section.status = data.status
    if data.linked_pr_url:
        section.linked_pr_url = data.linked_pr_url

    db.commit()

    return {
        "id": str(section.id),
        "title": section.title,
        "status": section.status,
        "linked_pr_url": section.linked_pr_url,
    }


class UpdateACStatusRequest(BaseModel):
    ac_id: str = Field(..., description="Acceptance criterion ID (from bead metadata)")
    status: str = Field(..., description="One of: not_met, met, waived")
    evidence: Optional[str] = Field(None, description="PR URL, test log, CI link — required for met/waived")


@router.post("/update-ac-status")
async def update_ac_status_on_bead(
    owner: str,
    repo: str,
    bead_id: str,
    data: UpdateACStatusRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Agent marks an acceptance criterion as met/not_met on a Dolt bead.
    Evidence is required for 'met'. Only humans can set 'waived'."""
    _verify_repo_access(owner, repo, db, current_user)

    if data.status not in ("not_met", "met", "waived"):
        raise HTTPException(status_code=422, detail="Status must be one of: not_met, met, waived")

    if data.status in ("met", "waived") and not data.evidence:
        raise HTTPException(status_code=422, detail=f"Evidence is required when setting status to '{data.status}'")

    if data.status == "waived" and getattr(current_user, "user_type", "human") == "agent":
        raise HTTPException(status_code=403, detail="Only humans can waive acceptance criteria")

    from ..services.beads import beads_service, dolt_execute, emit_event
    from ..services.spec_transactions import _parse_metadata
    from ..models.document import AcceptanceCriterion as ACModel
    import json
    import uuid as _uuid

    # ── Path 1: Postgres AcceptanceCriterion (UUID primary key). ──
    # ac_id may be a bead-metadata id (not a UUID), in which case this lookup is
    # skipped gracefully instead of raising a DB cast error.
    def _is_uuid(value: str) -> bool:
        try:
            _uuid.UUID(str(value))
            return True
        except (ValueError, AttributeError, TypeError):
            return False

    if _is_uuid(data.ac_id):
        pg_ac = db.query(ACModel).filter(ACModel.id == data.ac_id).first()
        if pg_ac:
            pg_ac.status = data.status
            pg_ac.evidence = data.evidence
            pg_ac.verified_by = current_user.id
            db.commit()

            # Compute all_met across the sibling ACs in the same section.
            siblings = db.query(ACModel).filter(ACModel.section_id == pg_ac.section_id).all()
            all_met = all(
                (s.status.value if hasattr(s.status, "value") else str(s.status)) in ("met", "waived")
                for s in siblings
            )
            return {
                "bead_id": bead_id,
                "ac_id": data.ac_id,
                "status": data.status,
                "evidence": data.evidence,
                "all_met": all_met,
                "source": "postgres",
            }

    # ── Path 2: bead metadata AC (fallback). ──
    bead = beads_service.get_bead(bead_id)
    if not bead:
        raise HTTPException(
            status_code=404,
            detail=f"Acceptance criterion '{data.ac_id}' could not be resolved: "
                   f"no Postgres AC with that id and bead '{bead_id}' was not found",
        )

    metadata = _parse_metadata(bead.get("metadata"))
    ac_list = metadata.get("acceptance_criteria", [])

    found = False
    for ac in ac_list:
        if ac.get("id") == data.ac_id:
            ac["status"] = data.status
            ac["evidence"] = data.evidence
            ac["verified_by"] = current_user.username
            found = True
            break

    if not found:
        raise HTTPException(
            status_code=404,
            detail=f"Acceptance criterion '{data.ac_id}' not found: not a Postgres AC and "
                   f"not present in bead '{bead_id}' metadata",
        )

    # Write updated ACs back to Dolt
    dolt_execute(
        "UPDATE issues SET metadata = JSON_SET(COALESCE(metadata, '{}'), "
        "'$.acceptance_criteria', CAST(:ac_json AS JSON)) WHERE id = :id",
        {"ac_json": json.dumps(ac_list), "id": bead_id},
    )

    # Log the activity
    emit_event(
        bead_id, "ac_status_changed", actor=current_user.username,
        old_value="not_met", new_value=data.status,
        comment=f"AC '{data.ac_id}' set to {data.status}. Evidence: {data.evidence or 'none'}",
    )

    all_met = all(ac.get("status") in ("met", "waived") for ac in ac_list)
    if all_met:
        emit_event(bead_id, "all_ac_met", actor=current_user.username,
                   comment="All acceptance criteria are now met")

    return {
        "bead_id": bead_id,
        "ac_id": data.ac_id,
        "status": data.status,
        "evidence": data.evidence,
        "all_met": all_met,
        "source": "bead",
    }
