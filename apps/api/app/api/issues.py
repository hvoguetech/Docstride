"""Issue API routes."""

import re
from datetime import datetime, timezone
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status, Query, Header
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, joinedload
from sqlalchemy import or_, and_, func

from ..core.database import get_db
from ..core.access import ensure_repo_access
from ..services import cost_service
from ..services import activity_log
from ..services import issue_graph
from ..services import issue_similarity
from ..services import mentions
from ..services import attachments
from ..services import repo_statuses
from ..services import issue_status
from ..services import issue_subscribers
from ..services import issue_assignee
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..models.user import User
from ..models.repository import Repository
from ..models.issue import Issue, IssueState, Label, Milestone, Comment
from ..models.issue_dependency import IssueDependency
from ..models.issue_carryover import IssueCarryover
from ..models.group import Group
from ..models.release import Release
from ..models.document import Document, DocumentRevision, Folder
from ..models.reference import issue_document_table, issue_folder_table
from ..schemas.document import DocumentResponse, IssueLinkedDocument, PrimarySpecResult
from ..services.event_bus import event_bus
from ..services.automation_engine import engine
from ..services.notifications import notify_assignment
from ..schemas.issue import (
    IssueCreate,
    IssueUpdate,
    IssueResponse,
    IssueRef,
    IssueListResponse,
    LabelCreate,
    LabelResponse,
    MilestoneCreate,
    MilestoneUpdate,
    MilestoneResponse,
    CommentCreate,
    CommentUpdate,
    CommentResponse
)
from ..schemas.gate import CheckTransitionRequest, CheckTransitionResponse
from ..core.actors import acts_as_agent
from ..core.issue_lock import lock_issue as lock_issue_row, lock_key

router = APIRouter()

# Register automation engine handlers for issue-related events
event_bus.on("issue_created", engine.process_event)
event_bus.on("issue_closed", engine.process_event)
event_bus.on("issue_state_changed", engine.process_event)
event_bus.on("issue_labeled", engine.process_event)
event_bus.on("issue_assigned", engine.process_event)
event_bus.on("comment_added", engine.process_event)
event_bus.on("milestone_closed", engine.process_event)
event_bus.on("issue_status_changed", engine.process_event)   # board status: in_progress / blocked / dev_done

# Register notification handlers for Slack integration
event_bus.on("issue_assigned", notify_assignment)
event_bus.on("issue_created", notify_assignment)
event_bus.on("review_requested", notify_assignment)
event_bus.on("document_locked", notify_assignment)
event_bus.on("release_shipped", notify_assignment)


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

    # Access: owner OR member of the repo's workspace (uses the repo's real workspace slug,
    # not a hardcoded one).
    ensure_repo_access(repository, current_user, db)

    return repository


# Issues endpoints

def _attach_parent_refs(db: Session, responses: List[IssueResponse]) -> List[IssueResponse]:
    """Populate each response's ``parent`` (IssueRef) via ONE batch query over 'parent' edges,
    so the Issues list can render an epic→children tree without an N+1 per row. Leaves ``parent``
    as ``None`` for top-level issues (and never overwrites an already-set parent)."""
    id_to_resp = {r.id: r for r in responses}
    if not id_to_resp:
        return responses
    rows = (
        db.query(IssueDependency.issue_id, Issue)
        .join(Issue, Issue.id == IssueDependency.depends_on_issue_id)
        .filter(
            IssueDependency.issue_id.in_(list(id_to_resp.keys())),
            IssueDependency.type == "parent",
        )
        .all()
    )
    for child_id, parent in rows:
        r = id_to_resp.get(child_id)
        if r is not None and r.parent is None:
            r.parent = IssueRef.from_orm(parent)
    return responses


@router.get("", response_model=IssueListResponse)
async def list_issues(
    owner: str,
    repo: str,
    skip: int = 0,
    limit: int = 50,
    state: Optional[str] = Query(None, pattern="^(open|closed|all)$"),
    status_filter: Optional[str] = Query(
        None, alias="status",
        description="Filter by board status (e.g. dev_done / in_progress / blocked). "
                    "Distinct from state: dev_done issues stay open.",
    ),
    labels: List[str] = Query([], description="Label names to filter by"),
    assignee: Optional[str] = None,
    milestone: Optional[str] = None,
    group: Optional[str] = None,
    release: Optional[str] = None,
    search: Optional[str] = None,
    ready: bool = Query(False, description="Only ready-to-work issues (open, no open blocker), priority-ordered"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key)
):
    """List issues in a repository.

    When ``ready=true`` the list is the agent work queue: open issues with no
    still-open ``blocks`` dependency, ordered by priority then age
    (services.issue_graph.get_ready_issues) — the same source the /tasks/queue
    endpoint uses. Other filters (state/sort) don't apply in ready mode; ``release``
    still scopes it. This lets the Issues page offer a "Ready to work" view + Claim
    action without a separate queue surface.
    """
    repository = get_repository_or_404(owner, repo, db, current_user)

    if ready:
        release_id = None
        if release:
            release_obj = db.query(Release).filter(
                Release.repository_id == repository.id,
                Release.name == release,
            ).first()
            # Unknown release name => empty queue (rather than the whole repo).
            if not release_obj:
                return IssueListResponse(issues=[], total=0, skip=skip, limit=limit)
            release_id = release_obj.id
        ready_issues = issue_graph.get_ready_issues(db, repository.id, release_id=release_id)
        total = len(ready_issues)
        # Slice before serialising so only the page's relationships load.
        page = ready_issues[skip: skip + limit]
        return IssueListResponse(
            issues=_attach_parent_refs(db, [IssueResponse.from_orm(issue) for issue in page]),
            total=total,
            skip=skip,
            limit=limit,
        )

    # Build query with eager loading
    query = db.query(Issue)\
        .options(
            joinedload(Issue.labels),
            joinedload(Issue.assignees),
            joinedload(Issue.milestone)
        )\
        .filter(Issue.repository_id == repository.id)

    # Filter by state
    if state and state != "all":
        query = query.filter(Issue.state == state)

    # Filter by board status (e.g. the dev_done review queue). Orthogonal to `state`:
    # dev_done issues stay open, so this slices the status axis independently.
    if status_filter:
        query = query.filter(Issue.status == status_filter)

    # Filter by labels / assignee — EXISTS, not a join, so an issue matching several labels is
    # counted once.
    if labels:
        query = query.filter(Issue.labels.any(Label.name.in_(labels)))

    if assignee:
        query = query.filter(Issue.assignees.any(User.username == assignee))

    # Filter by milestone
    if milestone:
        query = query.join(Issue.milestone).filter(Milestone.title == milestone)

    def _unknown(kind: str, value: str) -> IssueListResponse:
        # A filter naming something that doesn't exist matches nothing (it used to silently
        # return every issue, which misleads agents and people alike).
        return IssueListResponse(issues=[], total=0, skip=skip, limit=limit, unknown_filter={kind: value})

    # Filter by group — the group and every group nested under it (ltree subtree).
    if group:
        group_obj = db.query(Group).filter(
            Group.repository_id == repository.id,
            Group.name == group
        ).first()
        if group_obj is None:
            return _unknown("group", group)
        from sqlalchemy import cast
        from ..models.ltree_type import LTREE
        query = query.filter(Issue.groups.any(
            Group.path.op("<@")(cast(str(group_obj.path), LTREE))))

    # Filter by release
    if release:
        release_obj = db.query(Release).filter(
            Release.repository_id == repository.id,
            Release.name == release
        ).first()
        if release_obj is None:
            return _unknown("release", release)
        query = query.filter(Issue.release_id == release_obj.id)

    # Search in title and body
    if search:
        matches = [Issue.title.ilike(f"%{search}%"), Issue.body.ilike(f"%{search}%")]
        by_number = re.fullmatch(r"(?:#|[A-Za-z][A-Za-z0-9]{1,5}-)?(\d{1,9})", search.strip())
        if by_number:
            matches.append(Issue.number == int(by_number.group(1)))
        query = query.filter(or_(*matches))

    # Order by updated date (most recent first)
    query = query.order_by(Issue.updated_at.desc())

    total = query.count()
    issues = query.offset(skip).limit(limit).all()

    return IssueListResponse(
        issues=_attach_parent_refs(db, [IssueResponse.from_orm(issue) for issue in issues]),
        total=total,
        skip=skip,
        limit=limit
    )


@router.post("", response_model=IssueResponse, status_code=status.HTTP_201_CREATED)
async def create_issue(
    owner: str,
    repo: str,
    issue_data: IssueCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
    x_api_key: Optional[str] = Header(None),
):
    """Create a new issue. Accepts an agent API key (X-API-Key) as well as a JWT; an
    API-key request is recorded as agent-created (created_via='agent')."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    # Idempotent create (agent work journal): a repeated creation_key returns the existing issue.
    if issue_data.creation_key:
        _hit = db.query(Issue).filter(Issue.repository_id == repository.id,
                                      Issue.creation_key == issue_data.creation_key).first()
        if _hit is not None:
            return IssueResponse.from_orm(_hit)

    # Next issue number — atomically allocated per repo (serialized advisory lock, atlas #420).
    from ..services.issue_numbering import allocate_issue_number
    next_number = allocate_issue_number(db, repository.id)

    # Create issue
    issue_dict = issue_data.dict()
    if issue_dict.get('type') is None:
        issue_dict.pop('type', None)   # unset → the column default ('task')
    label_ids = issue_dict.pop('label_ids', [])
    assignee_ids = issue_dict.pop('assignee_ids', [])
    group_ids = issue_dict.pop('group_ids', [])
    attachment_ids = issue_dict.pop('attachment_ids', [])
    folder_ids = issue_dict.pop('folder_ids', [])

    issue = Issue(
        **issue_dict,
        repository_id=repository.id,
        number=next_number,
        author_id=current_user.id,
        # X-API-Key requests come from agents/automation (incl. the MCP server); the web
        # UI uses a JWT. Author stays the key's owner (accountability), created_via records
        # that an agent did it.
        created_via="agent" if x_api_key else "human",
    )

    db.add(issue)
    db.flush()  # Get issue.id before committing

    # Add labels
    if label_ids:
        labels = db.query(Label).filter(
            Label.id.in_(label_ids),
            Label.repository_id == repository.id
        ).all()
        issue.labels = labels

    # Add assignees (one person at most; an agent may be routed alongside)
    if assignee_ids:
        assignees = db.query(User).filter(User.id.in_(assignee_ids)).all()
        issue_assignee.check(assignees)
        issue.assignees = assignees

    # Add groups
    if group_ids:
        groups = db.query(Group).filter(
            Group.id.in_(group_ids),
            Group.repository_id == repository.id
        ).all()
        issue.groups = groups

    # Attach whole folders (atlas #255) — validate each belongs to this repo, then link
    # via issue_folders. Docs resolve recursively/live (see link_folder_to_issue).
    if folder_ids:
        valid_folder_ids = [
            f.id for f in db.query(Folder.id).filter(
                Folder.id.in_(folder_ids),
                Folder.repository_id == repository.id,
            ).all()
        ]
        for fid in valid_folder_ids:
            db.execute(issue_folder_table.insert().values(issue_id=issue.id, folder_id=fid))

    # Audit trail: record the creation (durable issue_events history).
    activity_log.record_event(
        db, "created", issue=issue, repository_id=repository.id,
        actor=current_user.username, actor_id=current_user.id,
    )

    db.commit()
    db.refresh(issue)

    # Emit automation event
    await event_bus.emit("issue_created", {
        "issue": {
            "id": str(issue.id),
            "title": issue.title,
            "number": issue.number,
            "state": str(issue.state.value) if issue.state else "open",
            "priority": str(issue.priority.value) if issue.priority else "normal",
        },
        "actor": {
            "id": str(current_user.id),
            "username": current_user.username,
        },
        "repository": {
            "id": str(repository.id),
            "name": repository.name,
        },
    })

    # Emit issue_labeled event if the new issue was created with labels
    if issue.labels:
        await event_bus.emit("issue_labeled", {
            "issue": {
                "id": str(issue.id),
                "title": issue.title,
                "number": issue.number,
            },
            "labels": [{"id": str(l.id), "name": l.name} for l in issue.labels],
            "actor": {
                "id": str(current_user.id),
                "username": current_user.username,
            },
            "repository": {
                "id": str(repository.id),
                "name": repository.name,
            },
        })

    # @mentions in the new issue's body.
    mentions.sync_mentions_safe(
        db, source_type="issue_body", source_id=issue.id,
        text=issue.body, author_id=current_user.id, repository=repository,
    )
    # Link any uploaded attachments to the issue body.
    attachments.link_attachments_safe(
        db, source_type="issue_body", source_id=issue.id,
        attachment_ids=attachment_ids, repository=repository,
    )

    return IssueResponse.from_orm(issue)


# ── Labels endpoints (must be before /{number} to avoid route conflict) ──

@router.post("/labels", response_model=LabelResponse, status_code=status.HTTP_201_CREATED)
async def create_label(
    owner: str,
    repo: str,
    label_data: LabelCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Create a new label."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    existing = db.query(Label).filter(
        Label.repository_id == repository.id,
        Label.name == label_data.name
    ).first()
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Label with this name already exists")
    label = Label(**label_data.dict(), repository_id=repository.id)
    db.add(label)
    db.commit()
    db.refresh(label)
    return LabelResponse.from_orm(label)


@router.get("/labels", response_model=List[LabelResponse])
async def list_labels(
    owner: str,
    repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key)
):
    """List all labels in a repository."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    labels = db.query(Label).filter(Label.repository_id == repository.id).order_by(Label.name).all()
    # One grouped count over the label link table, so the Labels page can show "N issues" per label.
    from ..models.issue import issue_label_table as il
    counts = dict(
        db.query(il.c.label_id, func.count(il.c.issue_id))
        .filter(il.c.label_id.in_([l.id for l in labels]))
        .group_by(il.c.label_id)
        .all()
    ) if labels else {}
    out = []
    for label in labels:
        r = LabelResponse.from_orm(label)
        r.issue_count = int(counts.get(label.id, 0))
        out.append(r)
    return out


@router.patch("/labels/{label_id}", response_model=LabelResponse)
async def update_label(
    owner: str,
    repo: str,
    label_id: str,
    label_data: LabelCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Update a label's name/description/color."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    label = db.query(Label).filter(Label.id == label_id, Label.repository_id == repository.id).first()
    if not label:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Label not found")
    for field, value in label_data.dict(exclude_unset=True).items():
        setattr(label, field, value)
    db.commit()
    db.refresh(label)
    return LabelResponse.from_orm(label)


@router.delete("/labels/{label_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_label(
    owner: str,
    repo: str,
    label_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Delete a label."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    label = db.query(Label).filter(Label.id == label_id, Label.repository_id == repository.id).first()
    if not label:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Label not found")
    db.delete(label)
    db.commit()


# ── Milestones endpoints (must be before /{number}) ──

@router.post("/milestones", response_model=MilestoneResponse, status_code=status.HTTP_201_CREATED)
async def create_milestone(
    owner: str,
    repo: str,
    milestone_data: MilestoneCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key)
):
    """Create a new milestone."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    milestone = Milestone(**milestone_data.dict(), repository_id=repository.id)
    db.add(milestone)
    db.commit()
    db.refresh(milestone)
    return MilestoneResponse.from_orm(milestone)


@router.get("/milestones", response_model=List[MilestoneResponse])
async def list_milestones(
    owner: str,
    repo: str,
    state: Optional[str] = Query(None, pattern="^(open|closed|all)$"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key)
):
    """List all milestones in a repository."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    query = db.query(Milestone).filter(Milestone.repository_id == repository.id)
    if state and state != "all":
        query = query.filter(Milestone.state == state)
    milestones = query.order_by(Milestone.created_at.desc()).all()
    return [MilestoneResponse.from_orm(milestone) for milestone in milestones]


def _get_milestone_or_404(owner, repo, milestone_id, db, current_user):
    repository = get_repository_or_404(owner, repo, db, current_user)
    m = db.query(Milestone).filter(Milestone.id == milestone_id, Milestone.repository_id == repository.id).first()
    if not m:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Milestone not found")
    return m


@router.get("/milestones/{milestone_id}", response_model=MilestoneResponse)
async def get_milestone(owner: str, repo: str, milestone_id: str,
                        db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Get a single milestone."""
    return MilestoneResponse.from_orm(_get_milestone_or_404(owner, repo, milestone_id, db, current_user))


@router.patch("/milestones/{milestone_id}", response_model=MilestoneResponse)
async def update_milestone(owner: str, repo: str, milestone_id: str, data: MilestoneUpdate,
                           db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Update a milestone (title/description/state/due_date)."""
    m = _get_milestone_or_404(owner, repo, milestone_id, db, current_user)
    old_state = str(m.state.value) if hasattr(m.state, "value") else str(m.state)
    for field, value in data.dict(exclude_unset=True).items():
        setattr(m, field, value)
    db.commit()
    db.refresh(m)

    # Emit milestone_closed when the milestone transitions to closed/completed
    new_state = str(m.state.value) if hasattr(m.state, "value") else str(m.state)
    if new_state in ("closed", "completed") and old_state not in ("closed", "completed"):
        await event_bus.emit("milestone_closed", {
            "milestone": {
                "id": str(m.id),
                "title": m.title,
                "state": new_state,
            },
            "actor": {
                "id": str(current_user.id),
                "username": current_user.username,
            },
            "repository": {
                "id": str(m.repository_id) if m.repository_id else None,
                "name": repo,
            },
        })

    return MilestoneResponse.from_orm(m)


@router.delete("/milestones/{milestone_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_milestone(owner: str, repo: str, milestone_id: str,
                           db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Delete a milestone (issues keep existing; milestone_id is set null via FK)."""
    m = _get_milestone_or_404(owner, repo, milestone_id, db, current_user)
    db.delete(m)
    db.commit()


# ── Transition gate check (must be before /{number} to avoid route conflict) ──

@router.post("/{number}/check-transition", response_model=CheckTransitionResponse)
async def check_transition(
    owner: str,
    repo: str,
    number: int,
    data: CheckTransitionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Check if an issue can transition to a new state, based on gate rules."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    issue = db.query(Issue).filter(
        Issue.repository_id == repository.id,
        Issue.number == number,
    ).first()

    if not issue:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Issue not found",
        )

    from ..services.gate_checker import gate_checker
    result = gate_checker.check_transition(issue, data.to_state, db)
    return result


class SetParentRequest(BaseModel):
    # null / 0 detaches the issue to top-level; otherwise the epic/parent issue number.
    parent_issue_number: Optional[int] = None


@router.post("/{number}/parent")
async def set_issue_parent(
    owner: str,
    repo: str,
    number: int,
    data: SetParentRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Set (or clear) an issue's parent — reparent an existing issue under an epic/parent.
    ``parent_issue_number`` null/0 detaches to top-level. Single-parent: any existing parent
    edge is replaced. Rejects self-parent and cycles (400). Reparenting is a manage-work
    action (consistent with create_task setting a parent at creation)."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    # One reparent at a time in a project: two at once could each pass the cycle check (A under B, B under
    # A) or both add a parent to the same issue.
    await lock_key(db, f"issue_tree:{repository.id}", "the issue tree")

    child = db.query(Issue).filter(
        Issue.repository_id == repository.id,
        Issue.number == number,
    ).first()
    if not child:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Issue not found")

    parent_id = None
    if data.parent_issue_number:
        parent = db.query(Issue).filter(
            Issue.repository_id == repository.id,
            Issue.number == data.parent_issue_number,
        ).first()
        if not parent:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Parent issue not found")
        parent_id = parent.id

    try:
        issue_graph.set_parent(db, child.id, parent_id, created_by=current_user.id)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    db.commit()

    parent = issue_graph.get_parent(db, child.id)
    return {
        "issue_number": child.number,
        "parent": IssueRef.from_orm(parent).model_dump(mode="json") if parent else None,
    }


class CarryoverCreate(BaseModel):
    # Session handoff for this issue — "what changed / decisions / open questions" + next steps.
    summary: str = Field(..., min_length=1)
    next_steps: Optional[str] = None


def _serialize_carryover(co: IssueCarryover) -> dict:
    return {
        "id": str(co.id),
        "summary": co.summary,
        "next_steps": co.next_steps,
        "author_username": co.author.username if co.author else None,
        "created_at": co.created_at.isoformat() if co.created_at else None,
    }


@router.post("/{number}/carryover", status_code=status.HTTP_201_CREATED)
async def save_carryover(
    owner: str,
    repo: str,
    number: int,
    data: CarryoverCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Save a session carryover for this issue (atlas #198) — a short handoff the NEXT
    session sees via get_issue_context, so work doesn't restart cold. Agent-authored,
    informational (not governed, never enters assemble_context)."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    issue = db.query(Issue).filter(
        Issue.repository_id == repository.id,
        Issue.number == number,
    ).first()
    if not issue:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Issue not found")

    co = IssueCarryover(
        issue_id=issue.id,
        repository_id=repository.id,
        author_id=current_user.id,
        summary=data.summary,
        next_steps=data.next_steps,
    )
    db.add(co)
    db.commit()
    db.refresh(co)
    return {"issue_number": issue.number, **_serialize_carryover(co)}


@router.get("/{number}/carryover")
async def list_carryover(
    owner: str,
    repo: str,
    number: int,
    limit: int = 5,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """The issue's carryovers, newest first (most recent handoff first)."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    issue = db.query(Issue).filter(
        Issue.repository_id == repository.id,
        Issue.number == number,
    ).first()
    if not issue:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Issue not found")
    rows = (
        db.query(IssueCarryover)
        .filter(IssueCarryover.issue_id == issue.id)
        .order_by(IssueCarryover.created_at.desc())
        .limit(max(1, min(limit, 25)))
        .all()
    )
    return {"items": [_serialize_carryover(c) for c in rows], "total": len(rows)}


class IssueLinkRequest(BaseModel):
    """Link this issue to another. ``type``:
      - ``related`` — undirected see-also / related-work link (no ordering, no gating),
      - ``blocks``  — THIS issue blocks the target (target can't proceed until this closes),
      - ``parent``  — the TARGET becomes this issue's parent (this issue is a child)."""
    target_issue_number: int
    type: str = "related"


def _issue_or_404(repository, number: int, db: Session) -> Issue:
    issue = db.query(Issue).filter(
        Issue.repository_id == repository.id, Issue.number == number,
    ).first()
    if not issue:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Issue not found")
    return issue


@router.get("/{number}/links")
async def get_issue_links(
    owner: str,
    repo: str,
    number: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Unified linked-issues view — everything connected to this issue in one shape a
    'Linked issues' panel (or a report) can render: blocks / blocked-by (dependencies),
    parent / children (hierarchy), and related (see-also)."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    issue = _issue_or_404(repository, number, db)
    parent = issue_graph.get_parent(db, issue.id)
    children = issue_graph.get_children(db, issue.id)
    return {
        "issue_number": issue.number,
        "blocked_by": issue_graph.get_blocked_by(db, issue.id),    # issues this one depends on
        "blocks": issue_graph.get_blocking(db, issue.id),          # issues this one blocks
        "parent": ({"number": parent.number, "title": parent.title,
                    "status": parent.state.value if hasattr(parent.state, "value") else str(parent.state)}
                   if parent else None),
        "children": [{"number": c.number, "title": c.title,
                      "status": c.state.value if hasattr(c.state, "value") else str(c.state)}
                     for c in children],
        "related": issue_graph.get_related(db, issue.id),
    }


@router.post("/{number}/links", status_code=status.HTTP_201_CREATED)
async def add_issue_link(
    owner: str,
    repo: str,
    number: int,
    data: IssueLinkRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Link this issue to another (related | blocks | parent). Organizing action — agents
    may link. Rejects self-links and cycles (400)."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    issue = _issue_or_404(repository, number, db)
    target = _issue_or_404(repository, data.target_issue_number, db)

    try:
        if data.type == "related":
            issue_graph.add_related(db, issue.id, target.id, created_by=current_user.id)
        elif data.type == "blocks":
            # THIS blocks TARGET  ⇒  target depends_on this
            issue_graph.add_dependency(db, target.id, issue.id, type="blocks", created_by=current_user.id)
        elif data.type == "parent":
            issue_graph.set_parent(db, issue.id, target.id, created_by=current_user.id)
        else:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                                detail="type must be one of: related, blocks, parent")
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    db.commit()
    return {"status": "linked", "issue_number": issue.number,
            "target_issue_number": target.number, "type": data.type}


@router.delete("/{number}/links/{target_number}")
async def remove_issue_link(
    owner: str,
    repo: str,
    number: int,
    target_number: int,
    type: str = Query("related", pattern="^(related|blocks|parent)$"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Remove a link between this issue and another (type must match how it was created)."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    issue = _issue_or_404(repository, number, db)
    target = _issue_or_404(repository, target_number, db)

    if type == "blocks":
        removed = issue_graph.remove_link(db, target.id, issue.id, "blocks")
    elif type == "parent":
        removed = issue_graph.remove_link(db, issue.id, target.id, "parent")
    else:
        removed = issue_graph.remove_link(db, issue.id, target.id, "related")
    db.commit()
    return {"status": "unlinked" if removed else "noop", "removed": removed}


@router.delete("/{number}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_issue(
    owner: str,
    repo: str,
    number: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Delete an issue for good (the issue page's ⋯ menu). Allowed for the workspace's owners and admins
    and for the person who created it. Its comments, history, subscribers, favourites and links go with it
    (database cascades); its sub-issues stay, just without a parent. Nothing is renumbered."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    issue = _issue_or_404(repository, number, db)
    if not (repo_statuses.can_manage(db, repository, current_user) or issue.author_id == current_user.id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the person who created this issue, or a workspace owner or admin, can delete it.",
        )
    issue_id = issue.id
    db.expunge(issue)
    # Core delete: the database's ON DELETE rules remove (or detach) everything that points at it.
    db.query(Issue).filter(Issue.id == issue_id).delete(synchronize_session=False)
    db.commit()
    return None


class SimilarQuery(BaseModel):
    """Find issues similar to a DRAFT (before it's filed) — the inline create-time dedup path."""
    title: str
    body: Optional[str] = None
    top_k: int = 5
    min_score: float = 0.75


@router.get("/{number}/similar")
async def get_similar_issues(
    owner: str,
    repo: str,
    number: int,
    top_k: int = Query(5, ge=1, le=25),
    min_score: float = Query(0.75, ge=0.0, le=1.0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Possible duplicates / related issues for an existing issue, by embedding similarity.
    Suggest-only — creates no links. Empty (clean no-op) when embeddings are unavailable."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    issue = _issue_or_404(repository, number, db)
    results = issue_similarity.similar_to_issue(db, issue, top_k=top_k, min_score=min_score)
    db.commit()  # embed_issue may have persisted this issue's embedding
    return {"issue_number": issue.number, "similar": results}


@router.post("/similar")
async def find_similar_issues_by_text(
    owner: str,
    repo: str,
    data: SimilarQuery,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Inline create-time dedup: given a draft {title, body}, return existing issues that
    look like duplicates/related — so the author sees them BEFORE filing. Stores nothing."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    results = issue_similarity.similar_to_text(
        db, repository.id, data.title, data.body, top_k=data.top_k, min_score=data.min_score)
    return {"similar": results}


@router.post("/reembed")
async def reembed_issues(
    owner: str,
    repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Backfill embeddings for all issues in the repo (idempotent; skips unchanged). Needed
    once so /similar has neighbors to match against; no-op without an embed key."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    result = issue_similarity.backfill(db, repository.id)
    db.commit()
    return result


# ── Issue detail endpoints ──

@router.get("/{number}", response_model=IssueResponse)
async def get_issue(
    owner: str,
    repo: str,
    number: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key)
):
    """Get an issue by number."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    issue = db.query(Issue)\
        .options(
            joinedload(Issue.labels),
            joinedload(Issue.assignees),
            joinedload(Issue.milestone)
        )\
        .filter(
            Issue.repository_id == repository.id,
            Issue.number == number
        ).first()

    if not issue:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Issue not found"
        )

    resp = IssueResponse.from_orm(issue)
    resp.attachments = attachments.serialized_for(db, "issue_body", issue.id, owner, repo)
    # Hierarchy edges via issue_dependencies type='parent': the epic/parent this rolls up
    # to (epic breakdowns set parent_bead_id) and its direct children, so a single read
    # shows where the issue sits in the tree.
    parent = issue_graph.get_parent(db, issue.id)
    resp.parent = IssueRef.from_orm(parent) if parent else None
    resp.children = [IssueRef.from_orm(c) for c in issue_graph.get_children(db, issue.id)]
    # Agent work journal: subtask rollup, plan rollup, latest agent progress.
    from ..services import agent_journal
    resp.subtasks = agent_journal.subtask_rollup(db, issue)
    _plan = agent_journal.plan_view(db, issue)
    resp.plan = {"version": _plan["version"], "rollup": _plan["rollup"]} if _plan["steps"] else None
    resp.agent_activity = agent_journal.agent_activity(db, issue)
    from ..services import agent_team
    resp.agent_lanes = agent_team.agent_lanes(db, issue)
    return resp


@router.get("/{number}/lifecycle")
async def get_lifecycle(
    owner: str,
    repo: str,
    number: int,
    workflow: str | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """The lifecycle phase rail for this issue under the active (or ?workflow=<slug>) methodology
    profile — computed from its spec/ACs/runs/PRs/release/status. Advisory (atlas #384/#387)."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    issue = db.query(Issue).filter(
        Issue.repository_id == repository.id, Issue.number == number
    ).first()
    if not issue:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Issue not found")
    from ..services import lifecycle
    return {"issue_number": number,
            **lifecycle.summary_for_issue(db, issue, workflow_slug=workflow, repository=repository)}


@router.patch("/{number}", response_model=IssueResponse)
async def update_issue(
    owner: str,
    repo: str,
    number: int,
    issue_data: IssueUpdate,
    db: Session = Depends(get_db),
    # Agents (X-API-Key) may update/transition issues; the transition gates in
    # gate_checker still enforce ACs/CI regardless of auth, and human-only actions
    # (spec approval, AC waiver, force-unlock) live on their own guarded endpoints.
    current_user: User = Depends(get_current_user_or_api_key)
):
    """Update an issue."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    issue = db.query(Issue).filter(
        Issue.repository_id == repository.id,
        Issue.number == number
    ).first()

    if not issue:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Issue not found"
        )
    # Edits to one issue run one at a time, so the expected_version check below and the version bump
    # are atomic: of two edits sent from the same version, the second gets 409 instead of overwriting.
    issue = await lock_issue_row(db, issue)   # one change at a time on this issue

    # Lock enforcement: only the lock holder may modify a locked issue.
    if issue.is_locked and issue.locked_by_id and issue.locked_by_id != current_user.id:
        holder = issue.locked_by.username if issue.locked_by else "another user"
        raise HTTPException(
            status_code=status.HTTP_423_LOCKED,
            detail=f"Issue is locked by {holder}. Unlock it first to make changes.",
        )

    # Capture old state before update for event emission
    old_state = str(issue.state.value) if issue.state else None

    # Snapshot old values for the durable audit trail (issue_events). Read associations
    # now, before any reassignment, so the diff at the end reflects the real change.
    _old_audit = {
        "title": issue.title,
        "body": issue.body,
        "type": issue.type,
        "priority": str(issue.priority.value) if issue.priority else None,
        "milestone_id": str(issue.milestone_id) if issue.milestone_id else None,
        "release_id": str(issue.release_id) if issue.release_id else None,
        "due_date": issue.due_date.isoformat() if issue.due_date else None,
        "estimate": str(issue.estimate) if issue.estimate is not None else None,
        "assignees": sorted(a.username for a in issue.assignees),
        "labels": sorted(l.name for l in issue.labels),
    }

    # Update basic fields
    update_dict = issue_data.dict(exclude_unset=True)
    label_ids = update_dict.pop('label_ids', None)
    assignee_ids = update_dict.pop('assignee_ids', None)
    group_ids = update_dict.pop('group_ids', None)
    body_attachment_ids = update_dict.pop('attachment_ids', None)

    # Optimistic concurrency (atlas #347): if the caller sent expected_version, reject a stale
    # write (based on a version other agents have since moved past) with 409 instead of silently
    # overwriting. On any applied edit below, bump the version. Opt-in — omitting it is unchanged.
    expected_version = update_dict.pop('expected_version', None)
    if expected_version is not None and expected_version != (issue.version or 1):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(f"Stale update: issue #{number} is at version {issue.version}, you sent "
                    f"{expected_version}. Re-read the issue and retry."),
        )
    # Status (repository statuses): a status key of this repository. Closed closes the issue and any other
    # status reopens a closed one, so it's turned into a state change here and goes through the same gates.
    new_status_key = update_dict.pop('status', None)
    status_row = None
    old_column = None
    if new_status_key is not None or 'state' in update_dict:
        _status_keys = [r.key for r in repo_statuses.ensure(db, repository.id)]
        old_column = repo_statuses.column_of(issue.state, issue.status, _status_keys)
    if new_status_key is not None:
        status_row = repo_statuses.resolve_for_issue(db, repository, new_status_key, current_user)
        want_closed = status_row.key == repo_statuses.CLOSED
        if update_dict.get('state') is not None:
            _sv = update_dict['state']
            _sv = _sv.value if hasattr(_sv, 'value') else str(_sv)
            if (_sv == 'closed') != want_closed:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Status '{status_row.label}' doesn't match state '{_sv}'",
                )
        elif want_closed and old_state != 'closed':
            update_dict['state'] = IssueState.CLOSED
        elif not want_closed and old_state == 'closed':
            update_dict['state'] = IssueState.OPEN

    if (update_dict or new_status_key is not None or label_ids is not None or assignee_ids is not None
            or group_ids is not None):
        issue.version = (issue.version or 1) + 1

    # Release scope-lock — freeze scope, allow progress (atlas #231). If this issue is in a
    # scope-locked release, its scope-defining fields (title/body) and release membership are
    # frozen; status/assignees/priority/labels/milestone stay editable so work still
    # progresses and closes. The release owner can /open the scope to edit. Checked BEFORE
    # the field-apply loop below so the old values are still intact for comparison.
    if issue.release_id:
        _rel = db.query(Release).filter(Release.id == issue.release_id).first()
        if _rel is not None and _rel.scope_locked:
            _frozen = []
            if 'title' in update_dict and update_dict.get('title') != issue.title:
                _frozen.append('title')
            if 'body' in update_dict and update_dict.get('body') != issue.body:
                _frozen.append('body')
            if 'release_id' in update_dict and \
                    str(update_dict.get('release_id') or '') != str(issue.release_id or ''):
                _frozen.append('release')
            if _frozen:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        f"Release '{_rel.name}' scope is locked — cannot change "
                        f"{', '.join(_frozen)} of an issue in it. Open the release scope to "
                        f"edit, or update status/assignees instead."
                    ),
                )

    # Close gate: an agent may only close an issue it holds the lock on ("must lock").
    closing = False
    if 'state' in update_dict:
        ns = update_dict['state']
        ns = ns.value if hasattr(ns, 'value') else str(ns)
        closing = ns == 'closed' and old_state != 'closed'
    if closing and acts_as_agent(current_user):
        if not (issue.is_locked and issue.locked_by_id == current_user.id):
            raise HTTPException(
                status_code=status.HTTP_423_LOCKED,
                detail="Agents must hold the issue lock to close it. Claim/lock the issue first.",
            )

    # Apply non-state field changes to the issue object first. The state change is
    # deferred until after the gate check so that gates which inspect associations
    # (e.g. has_assignee) see the updated data — but is still gated correctly.
    new_state_str = None
    state_change_requested = False
    if 'state' in update_dict:
        new_state = update_dict['state']
        new_state_str = str(new_state.value) if hasattr(new_state, 'value') else str(new_state)
        state_change_requested = new_state_str != old_state

    for field, value in update_dict.items():
        if field == 'state':
            continue  # defer state change until after the gate check
        setattr(issue, field, value)

    # Update labels if provided (apply before gate check so gates see new labels)
    labels_added = []
    if label_ids is not None:
        existing_label_ids = {str(l.id) for l in issue.labels}
        labels = db.query(Label).filter(
            Label.id.in_(label_ids),
            Label.repository_id == repository.id
        ).all()
        labels_added = [l for l in labels if str(l.id) not in existing_label_ids]
        issue.labels = labels

    # Update assignees if provided (apply before gate check so gates see new assignees)
    assignees_to_notify = []
    if assignee_ids is not None:
        assignees = db.query(User).filter(User.id.in_(assignee_ids)).all()
        before = list(issue.assignees or [])
        issue_assignee.check(assignees, before)   # one person at most
        issue.assignees = assignees
        issue_assignee.keep_subscribed(db, issue, before, assignees)
        assignees_to_notify = assignees

    # Update groups if provided
    if group_ids is not None:
        groups = db.query(Group).filter(
            Group.id.in_(group_ids),
            Group.repository_id == repository.id
        ).all()
        issue.groups = groups

    # Flush so the gate checker (which queries the session) sees the updated
    # associations without committing them yet.
    db.flush()

    # Check transition gates when state is being changed. Associations are already
    # applied above, so a has_assignee/has_label-type gate sees fresh data. If the
    # gate blocks, roll the whole PATCH back so nothing (including associations) is
    # persisted and the state is unchanged.
    if state_change_requested:
        from ..services.gate_checker import gate_checker
        result = gate_checker.check_transition(issue, new_state_str, db)
        if not result["allowed"]:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "message": "Transition blocked by gate rules",
                    "blockers": result["blockers"],
                }
            )
        # Gate passed — apply the state change.
        issue.state = update_dict['state']

    # Keep status in step with state: the status picked, or Closed on close / To do on reopen. The caller chose
    # it (a person → person, an agent's API call → agent); the history entry is recorded below.
    _chosen = issue_status.source_of(current_user, chosen=True)
    if status_row is not None:
        issue_status.set_status(db, issue, status_row.key, actor=current_user, source=_chosen,
                                record=False, force=True)
    elif state_change_requested:
        if new_state_str == 'closed':
            issue_status.set_status(db, issue, repo_statuses.CLOSED, actor=current_user, source=_chosen,
                                    record=False, force=True)
        elif old_state == 'closed' and issue.status == repo_statuses.CLOSED:
            issue_status.set_status(db, issue, repo_statuses.OPEN, actor=current_user, source=_chosen,
                                    record=False, force=True)

    # Release the claim lock on close — unconditionally, not only when the closer is the holder
    # (a closed issue must never remain locked/claimed; atlas #346 state-transition integrity).
    if closing and issue.is_locked:
        issue.is_locked = False
        issue.locked_by_id = None
        issue.locked_at = None
        issue.lock_reason = None

    # Readiness lifecycle (F16): a successful close of a spec-linked issue advances
    # each linked spec to 'done'. The gate above already verified all ACs are met
    # with evidence, so 'done' (complete; ACs met) is the correct terminal state.
    # Validated against SPEC_READINESS_TRANSITIONS inside the helper.
    if state_change_requested:
        from ..services.gate_checker import gate_checker as _gate_checker
        if new_state_str in _gate_checker.CLOSE_STATES:
            _gate_checker.advance_specs_to_done(issue, db)

    # ── Audit trail: record each changed field to issue_events (durable history). The
    # author stays whoever edited; an X-API-Key (agent) edit is still attributed to them.
    def _audit(event_type, old, new, comment=None):
        activity_log.record_event(
            db, event_type, issue=issue, repository_id=repository.id,
            actor=current_user.username, actor_id=current_user.id,
            old_value=old, new_value=new, comment=comment,
        )
    if state_change_requested:
        _ns = str(issue.state.value) if issue.state else None
        if _ns and _ns != old_state:
            _audit("closed" if _ns == "closed" else ("reopened" if old_state == "closed" else "state_changed"), old_state, _ns)
            if _ns == "closed":   # the accountable person accepts the open round (rounds, step 2)
                from ..services import rounds as _rounds
                _rounds.on_closed(db, issue, current_user)
    if old_column is not None:
        new_column = repo_statuses.column_of(issue.state, issue.status, _status_keys)
        # Closing and reopening to To do are already recorded as closed / reopened.
        if new_column != old_column and new_column != repo_statuses.CLOSED and not (
                old_column == repo_statuses.CLOSED and new_column == repo_statuses.OPEN):
            _audit("status_changed", old_column, new_column)
    if "title" in update_dict and issue.title != _old_audit["title"]:
        _audit("title_changed", _old_audit["title"], issue.title)
    if "body" in update_dict and issue.body != _old_audit["body"]:
        # Store the full before/after body so the audit trail preserves description
        # history (mirrors title_changed). Spec documents are versioned separately.
        _audit("body_changed", _old_audit["body"], issue.body, comment="Description edited")
    if "type" in update_dict and issue.type != _old_audit["type"]:
        _audit("type_changed", _old_audit["type"], issue.type)
    _np = str(issue.priority.value) if issue.priority else None
    if _np != _old_audit["priority"]:
        _audit("priority_changed", _old_audit["priority"], _np)
    _nd = issue.due_date.isoformat() if issue.due_date else None
    if _nd != _old_audit["due_date"]:
        _audit("due_date_changed", _old_audit["due_date"], _nd)
    _ne = str(issue.estimate) if issue.estimate is not None else None
    if _ne != _old_audit["estimate"]:
        _audit("estimate_changed", _old_audit["estimate"], _ne)
    _nm = str(issue.milestone_id) if issue.milestone_id else None
    if _nm != _old_audit["milestone_id"]:
        _audit("milestoned", _old_audit["milestone_id"], _nm, comment="Milestone changed")
    if (str(issue.release_id) if issue.release_id else None) != _old_audit["release_id"]:
        _audit("release_changed", None, None, comment="Release changed")
    if assignee_ids is not None:
        _na = sorted(a.username for a in issue.assignees)
        if _na != _old_audit["assignees"]:
            _audit("assigned", ", ".join(_old_audit["assignees"]) or "(none)", ", ".join(_na) or "(none)")
    if label_ids is not None:
        _nl = sorted(l.name for l in issue.labels)
        if _nl != _old_audit["labels"]:
            _audit("labeled", ", ".join(_old_audit["labels"]) or "(none)", ", ".join(_nl) or "(none)")

    db.commit()
    db.refresh(issue)

    # Re-sync @mentions in the (possibly edited) body — adds new, drops removed.
    mentions.sync_mentions_safe(
        db, source_type="issue_body", source_id=issue.id,
        text=issue.body, author_id=current_user.id, repository=repository,
    )
    if body_attachment_ids:
        attachments.link_attachments_safe(
            db, source_type="issue_body", source_id=issue.id,
            attachment_ids=body_attachment_ids, repository=repository,
        )

    # Emit issue_assigned event for each assignee (for Slack notifications)
    for assignee in assignees_to_notify:
        await event_bus.emit("issue_assigned", {
            "issue": {"id": str(issue.id), "title": issue.title, "number": issue.number},
            "assignee": {"id": str(assignee.id), "username": assignee.username},
            "actor": {"id": str(current_user.id), "username": current_user.username},
            "repository": {"id": str(repository.id), "name": repository.name},
        })

    # Emit issue_labeled event when labels were added (for automation triggers)
    if labels_added:
        await event_bus.emit("issue_labeled", {
            "issue": {
                "id": str(issue.id),
                "title": issue.title,
                "number": issue.number,
            },
            "labels": [{"id": str(l.id), "name": l.name} for l in labels_added],
            "actor": {"id": str(current_user.id), "username": current_user.username},
            "repository": {"id": str(repository.id), "name": repository.name},
        })

    # Emit automation events for state changes
    new_state = str(issue.state.value) if issue.state else None
    if old_state != new_state and new_state is not None:
        event_payload = {
            "issue": {
                "id": str(issue.id),
                "title": issue.title,
                "number": issue.number,
                "state": new_state,
                "priority": str(issue.priority.value) if issue.priority else "normal",
            },
            "old_state": old_state,
            "new_state": new_state,
            "actor": {
                "id": str(current_user.id),
                "username": current_user.username,
            },
            "repository": {
                "id": str(repository.id),
                "name": repository.name,
            },
        }
        await event_bus.emit("issue_state_changed", event_payload)

        # Also emit specific closed event
        if new_state == "closed":
            await event_bus.emit("issue_closed", event_payload)

    return IssueResponse.from_orm(issue)


# ── Issue lock endpoints ───────────────────────────────────────────────────


class IssueLockRequest(BaseModel):
    reason: Optional[str] = None
    force: bool = False  # a person — the repo owner or the issue's accountable person — may release someone else's claim


def _get_issue_or_404(owner: str, repo: str, number: int, db: Session, current_user: User):
    repository = get_repository_or_404(owner, repo, db, current_user)
    issue = db.query(Issue).filter(
        Issue.repository_id == repository.id,
        Issue.number == number,
    ).first()
    if not issue:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Issue not found")
    return repository, issue


@router.post("/{number}/lock", response_model=IssueResponse)
async def lock_issue(
    owner: str,
    repo: str,
    number: int,
    data: IssueLockRequest = IssueLockRequest(),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Lock an issue to the current user, signalling active work."""
    repository, issue = _get_issue_or_404(owner, repo, number, db, current_user)
    issue = await lock_issue_row(db, issue)   # one change at a time on this issue

    if issue.is_locked and issue.locked_by_id and issue.locked_by_id != current_user.id:
        holder = issue.locked_by.username if issue.locked_by else "another user"
        raise HTTPException(status_code=status.HTTP_423_LOCKED, detail=f"Issue is already locked by {holder}")

    # A person picking the issue up starts round 1 with the first phase in their hands, or takes the
    # phase handed on in the open round (rounds, step 2).
    from ..services import rounds as _rounds
    if issue.locked_by_id != current_user.id:
        _rounds.on_claim(db, issue, repository, current_user)
    issue.is_locked = True
    issue.locked_by_id = current_user.id
    issue.locked_at = func.now()
    issue.lock_reason = data.reason
    db.commit()
    await _rounds.flush_events(db, repository, current_user)
    db.refresh(issue)
    return IssueResponse.from_orm(issue)


@router.post("/{number}/unlock", response_model=IssueResponse)
async def unlock_issue(
    owner: str,
    repo: str,
    number: int,
    data: IssueLockRequest = IssueLockRequest(),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Unlock an issue. The lock holder can unlock. A person who is the repo owner or the issue's accountable
    person can force-release someone else's claim (docs/agent-loop-plan.md §4: force-releasing a hand-off is
    people-only); the claimed hand-off goes back to waiting for its owner."""
    repository, issue = _get_issue_or_404(owner, repo, number, db, current_user)
    issue = await lock_issue_row(db, issue)   # one change at a time on this issue

    if not issue.is_locked:
        return IssueResponse.from_orm(issue)

    is_holder = issue.locked_by_id == current_user.id
    may_force = False
    if data.force and not is_holder:
        from ..core.actors import is_agent_account
        from ..services.issue_next import accountable_person
        if not is_agent_account(current_user):
            person = accountable_person(db, issue, repository)
            may_force = repository.owner_id == current_user.id or (person is not None and person.id == current_user.id)
    if not is_holder and not may_force:
        holder = issue.locked_by.username if issue.locked_by else "another user"
        raise HTTPException(
            status_code=status.HTTP_423_LOCKED,
            detail=f"Issue is locked by {holder}. Only the holder can unlock (the owner or the accountable person may force-release).",
        )

    issue.is_locked = False
    issue.locked_by_id = None
    issue.locked_at = None
    issue.lock_reason = None
    from ..services import rounds as _rounds
    _rounds.on_release(db, issue)
    db.commit()
    db.refresh(issue)
    return IssueResponse.from_orm(issue)


@router.get("/{number}/cost")
async def get_issue_cost(
    owner: str,
    repo: str,
    number: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Per-issue agent cost (nhi.8): total_cost + tokens rolled up across every AgentRun that
    worked this issue, with a per-run breakdown. Cost is approximate (blended rate over
    undifferentiated total_tokens); total_cost is null until model_prices is configured."""
    _repository, issue = _get_issue_or_404(owner, repo, number, db, current_user)
    return cost_service.issue_cost(db, issue)


# Comments endpoints

@router.get("/{number}/comments", response_model=List[CommentResponse])
async def list_comments(
    owner: str,
    repo: str,
    number: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key)
):
    """List comments for an issue."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    issue = db.query(Issue).filter(
        Issue.repository_id == repository.id,
        Issue.number == number
    ).first()

    if not issue:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Issue not found"
        )

    comments = db.query(Comment)\
        .filter(Comment.issue_id == issue.id)\
        .order_by(Comment.created_at)\
        .all()

    from .comment_actions import reactions_by_comment
    reacts = reactions_by_comment(db, [c.id for c in comments], current_user)
    result = []
    for comment in comments:
        resp = CommentResponse.from_orm(comment)
        resp.attachments = attachments.serialized_for(db, "issue_comment", comment.id, owner, repo)
        resp.reactions = reacts.get(comment.id, [])
        result.append(resp)
    return result


@router.post("/{number}/comments", response_model=CommentResponse, status_code=status.HTTP_201_CREATED)
async def create_comment(
    owner: str,
    repo: str,
    number: int,
    comment_data: CommentCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key)  # agents may comment (collaboration)
):
    """Create a new comment."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    issue = db.query(Issue).filter(
        Issue.repository_id == repository.id,
        Issue.number == number
    ).first()

    if not issue:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Issue not found"
        )

    comment_dict = comment_data.dict()
    attachment_ids = comment_dict.pop("attachment_ids", [])
    step_id = comment_dict.pop("step_id", None)
    if step_id is not None:
        comment_dict["meta"] = {"step_id": str(step_id)}
    parent_id = comment_dict.pop("parent_id", None)
    if parent_id is not None:
        parent = db.query(Comment).filter(Comment.id == parent_id, Comment.issue_id == issue.id).first()
        if parent is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="The comment you replied to was not found")
        # One level deep: a reply to a reply joins the same thread.
        comment_dict["parent_id"] = parent.parent_id or parent.id
    comment = Comment(
        **comment_dict,
        issue_id=issue.id,
        author_id=current_user.id
    )
    db.add(comment)
    db.flush()
    # The commenter (and anyone they @mention) is subscribed; the other subscribers are notified.
    issue_subscribers.on_comment(db, issue, comment, current_user)
    db.commit()
    db.refresh(comment)

    # Emit comment_added event for automation triggers
    await event_bus.emit("comment_added", {
        "issue": {
            "id": str(issue.id),
            "title": issue.title,
            "number": issue.number,
        },
        "comment": {
            "id": str(comment.id),
            "body": comment.body,
        },
        "actor": {
            "id": str(current_user.id),
            "username": current_user.username,
        },
        "repository": {
            "id": str(repository.id),
            "name": repository.name,
        },
    })

    # Parse @mentions in the comment and file them (best-effort; never blocks the comment).
    mentions.sync_mentions_safe(
        db, source_type="issue_comment", source_id=comment.id,
        text=comment.body, author_id=current_user.id, repository=repository,
    )
    # Link any uploaded attachments to this comment (best-effort).
    attachments.link_attachments_safe(
        db, source_type="issue_comment", source_id=comment.id,
        attachment_ids=attachment_ids, repository=repository,
    )

    resp = CommentResponse.from_orm(comment)
    resp.attachments = attachments.serialized_for(db, "issue_comment", comment.id, owner, repo)
    return resp


# ── Issue-Document links ────────────────────────────────────────────────────


def _designate_primary_spec(db: Session, issue, document) -> None:
    """Make ``document`` the issue's PRIMARY spec (atlas #355): ensure the link exists, clear
    is_primary on the issue's other links (one-primary-per-issue), set it here, and stamp
    linked_revision_id = the doc's current revision (staleness anchor). Caller commits."""
    exists = db.execute(
        issue_document_table.select().where(
            and_(
                issue_document_table.c.issue_id == issue.id,
                issue_document_table.c.document_id == document.id,
            )
        )
    ).first()
    # Clear any other primary first (partial-unique index allows only one primary per issue).
    db.execute(
        issue_document_table.update()
        .where(
            and_(
                issue_document_table.c.issue_id == issue.id,
                issue_document_table.c.document_id != document.id,
            )
        )
        .values(is_primary=False)
    )
    values = {"is_primary": True, "linked_revision_id": document.current_revision_id}
    if exists:
        db.execute(
            issue_document_table.update()
            .where(
                and_(
                    issue_document_table.c.issue_id == issue.id,
                    issue_document_table.c.document_id == document.id,
                )
            )
            .values(**values)
        )
    else:
        db.execute(
            issue_document_table.insert().values(
                issue_id=issue.id, document_id=document.id, **values
            )
        )


def _spec_ac_summary(db: Session, issue, document) -> tuple:
    """(total, met, not_met) acceptance criteria for ``document`` as the issue's spec — mirrors
    the gate's scoping: the issue's own linked sections if any, else all of the doc's sections."""
    from ..models.document import AcceptanceCriterion, ACStatus, SpecSection

    own = db.query(SpecSection.id).filter(
        SpecSection.document_id == document.id,
        SpecSection.linked_issue_id == issue.id,
    ).all()
    if own:
        section_ids = [s.id for s in own]
    else:
        section_ids = [
            s.id for s in db.query(SpecSection.id).filter(SpecSection.document_id == document.id).all()
        ]
    if not section_ids:
        return (0, 0, 0)
    acs = db.query(AcceptanceCriterion.status).filter(
        AcceptanceCriterion.section_id.in_(section_ids)
    ).all()
    total = len(acs)
    met = sum(1 for (st,) in acs if st in (ACStatus.met, ACStatus.waived))
    return (total, met, total - met)


def _link_view(db: Session, issue, document, row) -> IssueLinkedDocument:
    """Build the governance link view for one linked doc from its join row."""
    view = IssueLinkedDocument.model_validate(document)
    view.is_primary = bool(row.is_primary)
    # Staleness: primary doc revised since it was linked as primary (link-level anchor).
    view.spec_is_stale = bool(
        row.is_primary
        and row.linked_revision_id is not None
        and document.current_revision_id is not None
        and document.current_revision_id != row.linked_revision_id
    )
    # Version pin (any link): which revision this issue refers to vs. the document's current one.
    ids = [i for i in (row.linked_revision_id, document.current_revision_id) if i is not None]
    numbers = dict(
        db.query(DocumentRevision.id, DocumentRevision.revision_number)
        .filter(DocumentRevision.id.in_(ids)).all()
    ) if ids else {}
    view.linked_revision_id = row.linked_revision_id
    view.linked_revision_number = numbers.get(row.linked_revision_id)
    view.current_revision_number = numbers.get(document.current_revision_id)
    view.link_is_stale = bool(
        row.linked_revision_id is not None
        and document.current_revision_id is not None
        and row.linked_revision_id != document.current_revision_id
    )
    return view


def _resolve_link_revision(db: Session, document, revision_number: Optional[int]):
    """The revision id a link pins to: the given published revision number, else the current one."""
    if revision_number is None:
        return document.current_revision_id
    rev = (db.query(DocumentRevision)
           .filter(DocumentRevision.document_id == document.id,
                   DocumentRevision.revision_number == revision_number).first())
    if rev is None or (document.draft_revision_id is not None and rev.id == document.draft_revision_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail=f"Version {revision_number} of this document not found")
    return rev.id


@router.post("/{number}/documents/{document_id}", response_model=IssueLinkedDocument)
async def link_document_to_issue(
    owner: str,
    repo: str,
    number: int,
    document_id: str,
    primary: bool = False,
    revision_number: Optional[int] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Link a document to an issue (idempotent — re-linking returns 200, not an error).

    Pass ``primary=true`` to designate it the issue's PRIMARY spec — the one that drives the
    AC close-gate (atlas #355). Otherwise it's a secondary reference.

    Links are VERSION-SPECIFIC: a new link pins the document's current revision, or
    ``revision_number`` to pin a specific published version. Re-linking with ``revision_number``
    re-pins an existing link (e.g. "update to latest").
    """
    # _get_issue_or_404 -> get_repository_or_404 already enforces ensure_repo_access.
    repository, issue = _get_issue_or_404(owner, repo, number, db, current_user)

    document = db.query(Document).filter(Document.id == document_id).first()
    if not document:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")

    pin = _resolve_link_revision(db, document, revision_number)
    link_where = and_(
        issue_document_table.c.issue_id == issue.id,
        issue_document_table.c.document_id == document.id,
    )
    before = db.execute(issue_document_table.select().where(link_where)).first()
    if primary:
        _designate_primary_spec(db, issue, document)
        if revision_number is not None:
            db.execute(issue_document_table.update().where(link_where).values(linked_revision_id=pin))
    else:
        existing = db.execute(issue_document_table.select().where(link_where)).first()
        if not existing:
            db.execute(
                issue_document_table.insert().values(
                    issue_id=issue.id,
                    document_id=document.id,
                    linked_revision_id=pin,
                )
            )
        elif revision_number is not None or existing.linked_revision_id is None:
            # Explicit re-pin, or upgrade an old unpinned link to a pinned one.
            db.execute(issue_document_table.update().where(link_where).values(linked_revision_id=pin))

    # Audit trail: linking a document, or moving which version the issue refers to, is an issue change.
    after = db.execute(issue_document_table.select().where(link_where)).first()
    def _ver(rev_id):
        if rev_id is None:
            return None
        n = db.query(DocumentRevision.revision_number).filter(DocumentRevision.id == rev_id).scalar()
        return f"v{n}" if n is not None else None
    if before is None:
        label = f"{document.title} ({_ver(after.linked_revision_id)})" if _ver(after.linked_revision_id) else document.title
        activity_log.record_event(db, "doc_linked", issue=issue, repository_id=repository.id,
                                  actor=current_user.username, actor_id=current_user.id,
                                  new_value=label)
    elif before.linked_revision_id != after.linked_revision_id and before.linked_revision_id is not None:
        activity_log.record_event(db, "doc_version_changed", issue=issue, repository_id=repository.id,
                                  actor=current_user.username, actor_id=current_user.id,
                                  old_value=_ver(before.linked_revision_id), new_value=_ver(after.linked_revision_id),
                                  comment=document.title)
    db.commit()

    row = db.execute(
        issue_document_table.select().where(
            and_(
                issue_document_table.c.issue_id == issue.id,
                issue_document_table.c.document_id == document.id,
            )
        )
    ).first()
    return _link_view(db, issue, document, row)


@router.put("/{number}/documents/{document_id}/primary", response_model=PrimarySpecResult)
async def set_primary_spec(
    owner: str,
    repo: str,
    number: int,
    document_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Designate a document as the issue's PRIMARY spec — the one whose acceptance criteria
    drive the close-gate (atlas #355). Links it if not already linked, clears any other primary,
    stamps the current revision for staleness, and returns the re-evaluated AC snapshot."""
    repository, issue = _get_issue_or_404(owner, repo, number, db, current_user)
    document = db.query(Document).filter(Document.id == document_id).first()
    if not document:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")

    _designate_primary_spec(db, issue, document)
    db.commit()
    db.refresh(document)

    total, met, not_met = _spec_ac_summary(db, issue, document)
    return PrimarySpecResult(
        issue_number=number,
        document_id=document.id,
        is_primary=True,
        spec_is_stale=False,  # just stamped to the current revision
        linked_revision_id=document.current_revision_id,
        current_revision_id=document.current_revision_id,
        readiness=getattr(document, "readiness", "draft"),
        is_locked=bool(getattr(document, "is_locked", False)),
        acceptance_total=total,
        acceptance_met=met,
        acceptance_not_met=not_met,
    )


@router.post("/{number}/view")
async def record_issue_view(
    owner: str,
    repo: str,
    number: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Record that the current user opened this issue, and return when they PREVIOUSLY opened it —
    the baseline for the issue page's "what changed since you last viewed" banner. One call does
    both so the page reads the old value and stores the new one atomically. ``previous_viewed_at``
    is null on a first visit."""
    from ..models.issue_view import IssueView

    _repository, issue = _get_issue_or_404(owner, repo, number, db, current_user)
    row = (db.query(IssueView)
           .filter(IssueView.user_id == current_user.id, IssueView.issue_id == issue.id)
           .with_for_update().first())
    previous = row.last_viewed_at if row else None
    now = datetime.now(timezone.utc)
    if row:
        row.last_viewed_at = now
    else:
        # Two tabs opening the issue at once both find no row: the second insert updates it, not a 500.
        from sqlalchemy.dialects.postgresql import insert as pg_insert
        db.execute(pg_insert(IssueView.__table__)
                   .values(user_id=current_user.id, issue_id=issue.id, last_viewed_at=now)
                   .on_conflict_do_update(index_elements=["user_id", "issue_id"], set_={"last_viewed_at": now}))
    db.commit()
    return {
        # Always UTC: the DB hands timestamps back in the session's zone, so the two would differ.
        "previous_viewed_at": previous.astimezone(timezone.utc).isoformat() if previous else None,
        "viewed_at": now.isoformat(),
    }


@router.get("/{number}/documents", response_model=List[IssueLinkedDocument])
async def list_issue_documents(
    owner: str,
    repo: str,
    number: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """List documents linked to an issue, with link-lifecycle governance (atlas #355): each
    carries is_primary and, for the primary, spec_is_stale. Primary first."""
    repository, issue = _get_issue_or_404(owner, repo, number, db, current_user)
    rows = db.execute(
        issue_document_table.select().where(issue_document_table.c.issue_id == issue.id)
    ).all()
    by_id = {}
    if rows:
        doc_ids = [r.document_id for r in rows]
        docs = db.query(Document).filter(Document.id.in_(doc_ids)).all()
        by_id = {d.id: d for d in docs}
    views = [_link_view(db, issue, by_id[r.document_id], r) for r in rows if r.document_id in by_id]
    views.sort(key=lambda v: (not v.is_primary, v.title or ""))  # primary first
    return views


@router.delete("/{number}/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def unlink_document_from_issue(
    owner: str,
    repo: str,
    number: int,
    document_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Unlink a document from an issue (idempotent). Removing the primary simply leaves the
    issue with no primary spec (the gate then falls back to any remaining linked docs)."""
    # _get_issue_or_404 -> get_repository_or_404 already enforces ensure_repo_access.
    repository, issue = _get_issue_or_404(owner, repo, number, db, current_user)

    linked = db.execute(issue_document_table.select().where(and_(
        issue_document_table.c.issue_id == issue.id,
        issue_document_table.c.document_id == document_id,
    ))).first()
    if linked is not None:
        title = db.query(Document.title).filter(Document.id == document_id).scalar()
        activity_log.record_event(db, "doc_unlinked", issue=issue, repository_id=repository.id,
                                  actor=current_user.username, actor_id=current_user.id,
                                  old_value=title or "a document")
    db.execute(
        issue_document_table.delete().where(
            and_(
                issue_document_table.c.issue_id == issue.id,
                issue_document_table.c.document_id == document_id,
            )
        )
    )
    db.commit()


# ── Folder attachments (atlas #255): attach a whole folder; docs resolve recursively ──

def _folder_and_descendants(db: Session, repository_id, root: "Folder") -> set:
    """All folder ids under ``root`` (inclusive), recursively, within the repo."""
    folders = db.query(Folder).filter(Folder.repository_id == repository_id).all()
    children: dict = {}
    for f in folders:
        children.setdefault(f.parent_id, []).append(f.id)
    seen: set = set()
    stack = [root.id]
    while stack:
        fid = stack.pop()
        if fid in seen:
            continue
        seen.add(fid)
        stack.extend(children.get(fid, []))
    return seen


def _docs_under_folder(db: Session, repository_id, root: "Folder") -> list:
    ids = _folder_and_descendants(db, repository_id, root)
    return (
        db.query(Document)
        .filter(Document.repository_id == repository_id, Document.folder_id.in_(ids))
        .order_by(Document.title)
        .all()
    )


def _folder_payload(db: Session, repository_id, folder: "Folder") -> dict:
    docs = _docs_under_folder(db, repository_id, folder)
    return {
        "id": str(folder.id),
        "name": folder.name,
        "path": folder.path,
        "document_count": len(docs),
        "documents": [DocumentResponse.model_validate(d).model_dump(mode="json") for d in docs],
    }


@router.post("/{number}/folders/{folder_id}")
async def link_folder_to_issue(
    owner: str,
    repo: str,
    number: int,
    folder_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Attach a folder to an issue (idempotent). Its documents — including all nested
    sub-folders — resolve live, so docs added to the folder later show up automatically."""
    repository, issue = _get_issue_or_404(owner, repo, number, db, current_user)
    folder = db.query(Folder).filter(
        Folder.id == folder_id, Folder.repository_id == repository.id
    ).first()
    if not folder:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Folder not found")

    existing = db.execute(
        issue_folder_table.select().where(
            and_(
                issue_folder_table.c.issue_id == issue.id,
                issue_folder_table.c.folder_id == folder.id,
            )
        )
    ).first()
    if not existing:
        db.execute(issue_folder_table.insert().values(issue_id=issue.id, folder_id=folder.id))
        db.commit()

    return _folder_payload(db, repository.id, folder)


@router.get("/{number}/folders")
async def list_issue_folders(
    owner: str,
    repo: str,
    number: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List folders attached to an issue, each with its recursively-resolved documents."""
    repository, issue = _get_issue_or_404(owner, repo, number, db, current_user)
    rows = db.execute(
        issue_folder_table.select().where(issue_folder_table.c.issue_id == issue.id)
    ).fetchall()
    fids = [r.folder_id for r in rows]
    if not fids:
        return []
    folders = db.query(Folder).filter(
        Folder.id.in_(fids), Folder.repository_id == repository.id
    ).order_by(Folder.path).all()
    return [_folder_payload(db, repository.id, f) for f in folders]


@router.delete("/{number}/folders/{folder_id}", status_code=status.HTTP_204_NO_CONTENT)
async def unlink_folder_from_issue(
    owner: str,
    repo: str,
    number: int,
    folder_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Detach a folder from an issue (its docs are no longer resolved for this issue)."""
    repository, issue = _get_issue_or_404(owner, repo, number, db, current_user)
    db.execute(
        issue_folder_table.delete().where(
            and_(
                issue_folder_table.c.issue_id == issue.id,
                issue_folder_table.c.folder_id == folder_id,
            )
        )
    )
    db.commit()