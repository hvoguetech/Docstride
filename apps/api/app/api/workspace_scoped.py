"""Workspace-scoped API routes for cross-repo projects, releases, and milestones."""

from typing import Optional
from pydantic import BaseModel
from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.orm import Session, joinedload
from sqlalchemy import func, or_

from ..core.database import get_db
from ..core.access import accessible_repo_ids, ensure_repo_access
from ..middleware.auth import get_current_user
from ..models.user import User
from ..models.workspace import Workspace
from ..models.repository import Repository
from ..models.project import Project, ProjectColumn, ProjectState
from ..models.release import Release, ReleaseState
from ..models.issue import Issue, IssueState, Milestone
from ..models.document import Document, DocumentRevision
from ..schemas.document import (
    DocumentCreate,
    DocumentResponse,
    DocumentListResponse,
    DocumentDetailResponse,
    DocumentRevisionResponse,
    DocumentRevisionSummaryResponse,
)
from ..schemas.project import (
    ProjectCreate,
    ProjectResponse,
    ProjectListResponse,
)
from ..schemas.release import (
    ReleaseCreate,
    ReleaseResponse,
    ReleaseListResponse,
)
from ..schemas.issue import (
    MilestoneCreate,
    MilestoneResponse,
)
from ..schemas.workspace import WorkspaceResponse

router = APIRouter()


def get_workspace_or_404(slug: str, db: Session, current_user: User) -> Workspace:
    """Get workspace by slug and verify access."""
    workspace = db.query(Workspace).filter(Workspace.slug == slug).first()
    if not workspace:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workspace not found",
        )
    # Access: owner OR any member (has a role in this workspace).
    from ..rbac.enforcer import get_user_roles
    if workspace.owner_id != current_user.id and not get_user_roles(current_user.username, workspace.slug):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied",
        )
    return workspace


# ── Workspace Roles (per-workspace, owner-editable permission matrix) ──

from ..rbac.enforcer import (
    EDITABLE_ROLES,
    MATRIX_RESOURCES,
    MATRIX_ACTIONS,
    ROLE_INVARIANTS,
    get_workspace_role_matrix,
    set_workspace_role_permissions,
)


class RolePermissionsUpdate(BaseModel):
    # {role: {resource: [actions]}} for one or more editable roles.
    roles: dict


@router.get("/roles")
async def list_workspace_roles(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Per-workspace permission matrix for admin/user/customer.

    Returns the live (editable) matrix plus ``is_owner`` so the UI knows whether
    to render edit controls, and ``invariants`` (locked cells) the owner can't remove.
    """
    workspace = get_workspace_or_404(slug, db, current_user)
    matrix = get_workspace_role_matrix(slug)
    roles_out = [{"role": role, "permissions": matrix[role]} for role in EDITABLE_ROLES]
    return {
        "roles": roles_out,
        "resources": MATRIX_RESOURCES,
        "actions": MATRIX_ACTIONS,
        "invariants": ROLE_INVARIANTS,
        "is_owner": workspace.owner_id == current_user.id,
    }


@router.put("/roles")
async def update_workspace_roles(
    slug: str,
    data: RolePermissionsUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Edit the per-workspace permission matrix — workspace OWNER only.

    Scoped to this workspace only (other tenants unaffected). Invariants are
    re-applied server-side so management rights can't be removed.
    """
    workspace = get_workspace_or_404(slug, db, current_user)
    if workspace.owner_id != current_user.id:
        raise HTTPException(403, "Only the workspace owner can edit role permissions")

    for role, perms in data.roles.items():
        if role not in EDITABLE_ROLES:
            raise HTTPException(400, f"Role '{role}' is not editable")
        if not isinstance(perms, dict):
            raise HTTPException(400, f"Permissions for '{role}' must be an object")
        set_workspace_role_permissions(slug, role, perms)

    matrix = get_workspace_role_matrix(slug)
    return {
        "roles": [{"role": role, "permissions": matrix[role]} for role in EDITABLE_ROLES],
        "resources": MATRIX_RESOURCES,
        "actions": MATRIX_ACTIONS,
        "invariants": ROLE_INVARIANTS,
        "is_owner": True,
    }


# ── Workspace Projects ────────────────────────────────────────


@router.get("/projects", response_model=ProjectListResponse)
async def list_workspace_projects(
    slug: str,
    state: Optional[str] = Query(None, pattern="^(open|closed|all)$"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List all projects in a workspace (cross-repo)."""
    workspace = get_workspace_or_404(slug, db, current_user)

    visible = accessible_repo_ids(db, workspace, current_user)
    if visible is None:
        # Full-access role: every repo in the workspace, plus workspace-level boards.
        repo_ids = [
            r.id
            for r in db.query(Repository.id)
            .filter(Repository.workspace_id == workspace.id)
            .all()
        ]
        query = db.query(Project).filter(
            or_(
                Project.workspace_id == workspace.id,
                Project.repository_id.in_(repo_ids),
            )
        )
    elif not visible:
        # Confined role with no assigned projects — nothing to show.
        return ProjectListResponse(projects=[], total=0)
    else:
        # Confined role: only projects in repos assigned to / owned by the user.
        query = db.query(Project).filter(Project.repository_id.in_(visible))

    if state and state != "all":
        query = query.filter(Project.state == state)

    projects = query.order_by(Project.created_at.desc()).all()

    return ProjectListResponse(
        projects=[ProjectResponse.from_orm(p) for p in projects],
        total=len(projects),
    )


@router.post("/projects", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
async def create_workspace_project(
    slug: str,
    project_data: ProjectCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a workspace-level project (not tied to a single repo)."""
    workspace = get_workspace_or_404(slug, db, current_user)

    project = Project(
        name=project_data.name,
        description=project_data.description,
        workspace_id=workspace.id,
        repository_id=None,
    )
    db.add(project)
    db.flush()

    # Create default columns
    default_columns = [
        {"name": "To Do", "position": 0},
        {"name": "In Progress", "position": 1},
        {"name": "Done", "position": 2},
    ]
    for col_data in default_columns:
        column = ProjectColumn(**col_data, project_id=project.id)
        db.add(column)

    db.commit()

    # Reload with columns
    project = (
        db.query(Project)
        .options(joinedload(Project.columns))
        .filter(Project.id == project.id)
        .first()
    )

    return ProjectResponse.from_orm(project)


# ── Workspace Releases ────────────────────────────────────────


@router.get("/releases", response_model=ReleaseListResponse)
async def list_workspace_releases(
    slug: str,
    state: Optional[str] = Query(None, pattern="^(planned|in_progress|released|cancelled|all)$"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List all releases in a workspace (cross-repo)."""
    workspace = get_workspace_or_404(slug, db, current_user)

    visible = accessible_repo_ids(db, workspace, current_user)
    if visible is None:
        # Full-access role: every repo in the workspace, plus workspace-level releases.
        repo_ids = [
            r.id
            for r in db.query(Repository.id)
            .filter(Repository.workspace_id == workspace.id)
            .all()
        ]
        query = db.query(Release).filter(
            or_(
                Release.workspace_id == workspace.id,
                Release.repository_id.in_(repo_ids),
            )
        )
    elif not visible:
        # Confined role with no assigned projects.
        return ReleaseListResponse(releases=[], total=0)
    else:
        # Confined role: only releases tied to projects assigned to / owned by the user.
        query = db.query(Release).filter(Release.repository_id.in_(visible))

    if state and state != "all":
        query = query.filter(Release.state == state)

    releases = query.order_by(Release.created_at.desc()).all()

    # Add computed issue counts for each release
    release_responses = []
    for release in releases:
        issue_counts = (
            db.query(Issue.state, func.count(Issue.id).label("count"))
            .filter(Issue.release_id == release.id)
            .group_by(Issue.state)
            .all()
        )

        counts_dict = {str(s): c for s, c in issue_counts}
        open_count = counts_dict.get("open", 0)
        closed_count = counts_dict.get("closed", 0)
        total_count = open_count + closed_count
        progress = (closed_count / total_count * 100) if total_count > 0 else 0.0

        release_data = ReleaseResponse.from_orm(release)
        release_data.issue_count_open = open_count
        release_data.issue_count_closed = closed_count
        release_data.issue_count_total = total_count
        release_data.progress_percentage = round(progress, 2)

        release_responses.append(release_data)

    return ReleaseListResponse(
        releases=release_responses,
        total=len(release_responses),
    )


@router.post("/releases", response_model=ReleaseResponse, status_code=status.HTTP_201_CREATED)
async def create_workspace_release(
    slug: str,
    release_data: ReleaseCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a workspace-level release (spans multiple repos)."""
    workspace = get_workspace_or_404(slug, db, current_user)

    release = Release(
        name=release_data.name,
        description=release_data.description,
        target_date=release_data.target_date,
        workspace_id=workspace.id,
        repository_id=None,
    )
    db.add(release)
    db.commit()
    db.refresh(release)

    return ReleaseResponse.from_orm(release)


# ── Workspace Milestones ──────────────────────────────────────


@router.get("/milestones")
async def list_workspace_milestones(
    slug: str,
    state: Optional[str] = Query(None, pattern="^(open|closed|all)$"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List all milestones in a workspace (cross-repo)."""
    workspace = get_workspace_or_404(slug, db, current_user)

    visible = accessible_repo_ids(db, workspace, current_user)
    if visible is None:
        # Full-access role: every repo in the workspace, plus workspace-level milestones.
        repo_ids = [
            r.id
            for r in db.query(Repository.id)
            .filter(Repository.workspace_id == workspace.id)
            .all()
        ]
        query = db.query(Milestone).filter(
            or_(
                Milestone.workspace_id == workspace.id,
                Milestone.repository_id.in_(repo_ids),
            )
        )
    elif not visible:
        # Confined role with no assigned projects.
        return {"milestones": [], "total": 0}
    else:
        # Confined role: only milestones tied to projects assigned to / owned by the user.
        query = db.query(Milestone).filter(Milestone.repository_id.in_(visible))

    if state and state != "all":
        query = query.filter(Milestone.state == state)

    milestones = query.order_by(Milestone.created_at.desc()).all()

    # Add issue counts per milestone
    milestone_responses = []
    for milestone in milestones:
        issue_counts = (
            db.query(Issue.state, func.count(Issue.id).label("count"))
            .filter(Issue.milestone_id == milestone.id)
            .group_by(Issue.state)
            .all()
        )

        counts_dict = {str(s): c for s, c in issue_counts}
        open_count = counts_dict.get("open", 0)
        closed_count = counts_dict.get("closed", 0)

        ms_data = MilestoneResponse.from_orm(milestone)
        milestone_responses.append({
            **ms_data.model_dump(mode="json"),
            "issue_count_open": open_count,
            "issue_count_closed": closed_count,
            "issue_count_total": open_count + closed_count,
        })

    return {
        "milestones": milestone_responses,
        "total": len(milestone_responses),
    }


@router.post("/milestones", status_code=status.HTTP_201_CREATED)
async def create_workspace_milestone(
    slug: str,
    milestone_data: MilestoneCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a workspace-level milestone (spans multiple repos)."""
    workspace = get_workspace_or_404(slug, db, current_user)

    milestone = Milestone(
        title=milestone_data.title,
        description=milestone_data.description,
        due_date=milestone_data.due_date,
        release_id=milestone_data.release_id,
        workspace_id=workspace.id,
        repository_id=None,
    )
    db.add(milestone)
    db.commit()
    db.refresh(milestone)

    return MilestoneResponse.from_orm(milestone)


# ── Workspace Documents ──────────────────────────────────────


@router.get("/documents", response_model=DocumentListResponse)
async def list_workspace_documents(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List all documents in a workspace."""
    workspace = get_workspace_or_404(slug, db, current_user)

    visible = accessible_repo_ids(db, workspace, current_user)
    query = db.query(Document).filter(Document.workspace_id == workspace.id)
    if visible is not None:
        # Confined role: workspace-level knowledge (no repository) is shared and stays
        # visible; only docs tied to a project the user can't access are hidden.
        query = query.filter(
            or_(
                Document.repository_id.is_(None),
                Document.repository_id.in_(visible) if visible else False,
            )
        )

    docs = query.order_by(Document.updated_at.desc()).all()
    return DocumentListResponse(
        documents=[DocumentResponse.model_validate(d) for d in docs],
        total=len(docs),
    )


@router.post("/documents", response_model=DocumentResponse, status_code=status.HTTP_201_CREATED)
async def create_workspace_document(
    slug: str,
    data: DocumentCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a workspace-level document (not tied to a repo)."""
    workspace = get_workspace_or_404(slug, db, current_user)

    document = Document(
        title=data.title,
        workspace_id=workspace.id,
        repository_id=None,
        author_id=current_user.id,
        folder_id=data.folder_id,
    )
    db.add(document)
    db.flush()

    try:  # FGA placement (workspace-level doc: author + folder; repo-less). No-op while off.
        from ..rbac import fga
        fga.set_document_placement(document.id, current_user.username, folder_id=data.folder_id)
    except Exception:
        pass

    # Create first revision if content provided
    if data.content_json is not None:
        revision = DocumentRevision(
            document_id=document.id,
            revision_number=1,
            editor_id=current_user.id,
            title=data.title,
            content_json=data.content_json,
            content_html=data.content_html,
            content_text=data.content_text,
            summary=data.summary or "Initial revision",
        )
        db.add(revision)
        db.flush()
        document.current_revision_id = revision.id

    db.commit()
    db.refresh(document)

    return DocumentResponse.model_validate(document)


# ── Workspace Dashboard ──────────────────────────────────────


@router.get("/dashboard")
async def workspace_dashboard(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Aggregate stats across all repos in a workspace."""
    workspace = get_workspace_or_404(slug, db, current_user)

    visible = accessible_repo_ids(db, workspace, current_user)
    if visible is not None and not visible:
        # Confined role with no assigned projects.
        repo_rows = []
    else:
        repo_query = (
            db.query(Repository, User.username)
            .join(User, Repository.owner_id == User.id)
            .filter(Repository.workspace_id == workspace.id)
        )
        if visible is not None:
            # Confined role: only show projects assigned to / owned by the user.
            repo_query = repo_query.filter(Repository.id.in_(visible))
        repo_rows = repo_query.all()
    repos = [r for (r, _u) in repo_rows]
    owner_by_repo = {r.id: username for (r, username) in repo_rows}
    repo_ids = [r.id for r in repos]

    total_issues = (
        db.query(func.count(Issue.id))
        .filter(Issue.repository_id.in_(repo_ids))
        .scalar()
        if repo_ids
        else 0
    )
    open_issues = (
        db.query(func.count(Issue.id))
        .filter(
            Issue.repository_id.in_(repo_ids),
            Issue.state == "open",
        )
        .scalar()
        if repo_ids
        else 0
    )

    total_projects = (
        db.query(func.count(Project.id))
        .filter(
            or_(
                Project.workspace_id == workspace.id,
                Project.repository_id.in_(repo_ids) if repo_ids else False,
            )
        )
        .scalar()
    )

    total_releases = (
        db.query(func.count(Release.id))
        .filter(
            or_(
                Release.workspace_id == workspace.id,
                Release.repository_id.in_(repo_ids) if repo_ids else False,
            )
        )
        .scalar()
    )

    total_milestones = (
        db.query(func.count(Milestone.id))
        .filter(
            or_(
                Milestone.workspace_id == workspace.id,
                Milestone.repository_id.in_(repo_ids) if repo_ids else False,
            )
        )
        .scalar()
    )

    return {
        "workspace": WorkspaceResponse.from_orm(workspace).model_dump(mode="json"),
        "stats": {
            "repositories": len(repos),
            "total_issues": total_issues,
            "open_issues": open_issues,
            "closed_issues": total_issues - open_issues,
            "projects": total_projects,
            "releases": total_releases,
            "milestones": total_milestones,
        },
        "repositories": [
            {
                "id": str(r.id),
                "name": r.name,
                "description": r.description,
                "owner": owner_by_repo.get(r.id),
            }
            for r in repos
        ],
    }


@router.get("/specs")
async def workspace_specs(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Workspace-level (repo-less) specs — one row per active workspace document with no project,
    mirroring the repo specs-overview shape (readiness, AC coverage, quality, lock, updated_at).
    These are the 'unassigned' specs born intent-first in the Builder (atlas #401 Phase 2)."""
    from ..models.document import SpecSection, AcceptanceCriterion, ACStatus, ContextStatus
    from ..models.spec_quality_score import SpecQualityScore

    ws = get_workspace_or_404(slug, db, current_user)
    docs = (
        db.query(Document)
        .filter(Document.workspace_id == ws.id,
                Document.repository_id.is_(None),
                Document.context_status == ContextStatus.active)
        .order_by(Document.updated_at.desc())
        .all()
    )
    if not docs:
        return []
    doc_ids = [d.id for d in docs]

    ac_total: dict = {}
    ac_met: dict = {}
    for did, st in (
        db.query(SpecSection.document_id, AcceptanceCriterion.status)
        .join(AcceptanceCriterion, AcceptanceCriterion.section_id == SpecSection.id)
        .filter(SpecSection.document_id.in_(doc_ids)).all()
    ):
        ac_total[did] = ac_total.get(did, 0) + 1
        if st in (ACStatus.met, ACStatus.waived):
            ac_met[did] = ac_met.get(did, 0) + 1

    cur_rev = {d.id: d.current_revision_id for d in docs}
    q_sum: dict = {}
    q_cnt: dict = {}
    for did, rid, score in (
        db.query(SpecQualityScore.document_id, SpecQualityScore.revision_id, SpecQualityScore.score)
        .filter(SpecQualityScore.document_id.in_(doc_ids)).all()
    ):
        if rid == cur_rev.get(did):
            q_sum[did] = q_sum.get(did, 0) + score
            q_cnt[did] = q_cnt.get(did, 0) + 1

    out = []
    for d in docs:
        cnt = q_cnt.get(d.id, 0)
        out.append({
            "id": str(d.id),
            "title": d.title,
            "readiness": d.readiness.value if hasattr(d.readiness, "value") else d.readiness,
            "category_slug": getattr(d.category, "slug", None),
            "is_locked": bool(d.is_locked),
            "ac_met": ac_met.get(d.id, 0),
            "ac_total": ac_total.get(d.id, 0),
            "quality_aggregate": round(q_sum[d.id] / cnt) if cnt else None,
            "updated_at": d.updated_at.isoformat() if d.updated_at else None,
        })
    return out


@router.get("/documents/{doc_id}", response_model=DocumentDetailResponse)
async def workspace_document(
    slug: str,
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Read a workspace-level (repo-less) document with its current revision + revision history —
    the workspace-scoped mirror of the repo docs GET, so specs born intent-first in the Builder
    are openable without a project (atlas #401 Phase 2b). Access is workspace membership; the
    document must belong to this workspace and have no repository."""
    ws = get_workspace_or_404(slug, db, current_user)
    document = (
        db.query(Document)
        .filter(Document.id == doc_id,
                Document.workspace_id == ws.id,
                Document.repository_id.is_(None))
        .first()
    )
    if not document:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")

    resp = DocumentDetailResponse.model_validate(document)
    if document.current_revision_id:
        revision = db.query(DocumentRevision).filter(
            DocumentRevision.id == document.current_revision_id,
        ).first()
        if revision:
            resp.current_revision = DocumentRevisionResponse.model_validate(revision)
    resp.revisions = [
        DocumentRevisionSummaryResponse.model_validate(r)
        for r in db.query(DocumentRevision).filter(
            DocumentRevision.document_id == document.id,
        ).order_by(DocumentRevision.revision_number.desc()).all()
    ]
    return resp


class RouteDocumentRequest(BaseModel):
    owner: str
    repo: str


@router.post("/documents/{doc_id}/route")
async def route_workspace_document(
    slug: str,
    doc_id: str,
    body: RouteDocumentRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Late-bind a repo-less workspace spec to a home PROJECT (atlas #401 Phase 3).

    Sets ``repository_id`` so the spec leaves the workspace's unassigned list and joins that
    project's Spec Board + docs surface, and becomes decomposable there (the existing repo
    decomposition machinery then forms the issue↔doc links). The doc must currently be repo-less
    and in this workspace; the target project must live in the SAME workspace and be accessible
    to the caller. Returns the repo-scoped spec URL to navigate to the full editor."""
    ws = get_workspace_or_404(slug, db, current_user)
    document = (
        db.query(Document)
        .filter(Document.id == doc_id,
                Document.workspace_id == ws.id,
                Document.repository_id.is_(None))
        .first()
    )
    if not document:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")

    repository = (
        db.query(Repository).join(User, Repository.owner_id == User.id)
        .filter(User.username == body.owner, Repository.name == body.repo).first()
    )
    if repository is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
    if str(repository.workspace_id) != str(ws.id):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="Project is not in this workspace")
    ensure_repo_access(repository, current_user, db)  # 403 unless the caller may access the project

    document.repository_id = repository.id
    db.commit()
    db.refresh(document)
    return {
        "document_id": str(document.id),
        "owner": body.owner,
        "repo": body.repo,
        "spec_url": f"/{body.owner}/{body.repo}/docs/{document.id}",
    }
