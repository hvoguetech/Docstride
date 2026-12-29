"""Workspace-scoped API routes for cross-repo projects, releases, and milestones."""

import hashlib
import io
import logging
import os
import uuid
from typing import Optional
from pydantic import BaseModel, Field
from fastapi import APIRouter, Depends, HTTPException, status, Query, UploadFile, File, Form
from fastapi import Response
from fastapi.responses import FileResponse, StreamingResponse, RedirectResponse
from sqlalchemy.orm import Session, joinedload
from sqlalchemy import func, or_

from ..core.database import get_db
from ..core.access import accessible_repo_ids, ensure_repo_access
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..models.user import User
from ..models.workspace import Workspace
from ..models.repository import Repository
from ..models.project import Project, ProjectColumn, ProjectState
from ..models.release import Release, ReleaseState
from ..models.issue import Issue, IssueState, Milestone
from ..models.document import (
    Document, DocumentRevision, Folder, ContextStatus,
    DocumentReview, DocumentComment, DocumentCommentReaction, DocumentSuggestion,
    ReviewStatus,
)
from ..models.file import FileAsset, FileVersion
from ..models.document_share import DocumentShare, SHARE_ROLES
from ..services.object_store import blob_store, make_key
from ..services.event_bus import event_bus
from ..services.document_versions import lock_document, source_number, prepare_publish
from ..schemas.document import (
    DocumentCreate,
    DocumentResponse,
    DocumentListResponse,
    DocumentListingResponse,
    DocumentListingRow,
    DocumentReviewerRef,
    DocumentDetailResponse,
    DocumentRevisionResponse,
    DocumentRevisionSummaryResponse,
    DocumentReviewCreate,
    DocumentReviewResponse,
    DocumentCommentCreate,
    DocumentReviewBatchSubmit,
    DocumentCommentUpdate,
    DocumentSuggestionCreate,
    FolderCreate,
    FolderUpdate,
    FolderResponse,
)
from ..rbac.enforcer import get_user_roles, get_workspace_members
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

logger = logging.getLogger(__name__)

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
    if workspace.owner_id != current_user.id and not get_user_roles(current_user.username, workspace.slug):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied",
        )
    return workspace


# ── Docs decoupling (atlas #421/#423): grant-based workspace docs & folders ──
# Documents/folders are workspace-level, independent of projects. Access is grant-based:
# owner/admin (managers) see everything; everyone else — members AND non-members — sees only
# what FGA grants them (workspace doc-space grant, per-doc/folder share, workspace-public, or
# authorship). A plain member with no grant sees nothing (hard cutover). With FGA OFF we keep
# the legacy member-visibility rule so today's prod behavior is unchanged.


def _ws_access(slug: str, db: Session, current_user: User):
    """(workspace, is_member, is_manager). 404 if the workspace is missing. Does NOT 403 —
    non-members are allowed to reach grant-based endpoints (their access is decided by FGA)."""
    workspace = db.query(Workspace).filter(Workspace.slug == slug).first()
    if not workspace:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    roles = get_user_roles(current_user.username, slug) or []
    is_owner = workspace.owner_id == current_user.id
    is_member = is_owner or bool(roles)
    is_manager = is_owner or "admin" in roles
    return workspace, is_member, is_manager


def _ws_folder_path(db: Session, workspace_id, parent_id, name: str, folder_id) -> str:
    """LTREE path for a workspace folder (mirrors folders._build_path; unique id-suffixed labels)."""
    from .folders import folder_ltree_label
    label = folder_ltree_label(name, folder_id)
    if parent_id is None:
        return label
    parent = db.query(Folder).filter(
        Folder.id == parent_id, Folder.workspace_id == workspace_id).first()
    return f"{parent.path}.{label}" if parent and parent.path else label


# ── Workspace Roles (per-workspace, owner-editable permission matrix) ──

from ..rbac.enforcer import (
    EDITABLE_ROLES,
    MATRIX_RESOURCES,
    MATRIX_ACTIONS,
    ROLE_INVARIANTS,
    get_workspace_role_matrix,
    set_workspace_role_permissions,
)
from ..core.actors import acts_as_agent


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
    include_archived: bool = Query(False, description="Include superseded/deprecated documents"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List workspace documents the caller may see (docs decoupling #421, grant-based).

    FGA on: owner/admin see every doc; everyone else sees only docs reachable via a grant
    (workspace doc-space grant, per-doc/folder share, workspace-public, or authorship) — a
    plain member with no grant sees nothing (hard cutover); a true outsider with no grant
    gets 403. FGA off: legacy member visibility (unchanged from today)."""
    from ..rbac import fga

    workspace, is_member, is_manager = _ws_access(slug, db, current_user)

    query = db.query(Document).filter(Document.workspace_id == workspace.id)
    if not include_archived:
        query = query.filter(Document.context_status == ContextStatus.active)
    docs = query.order_by(Document.updated_at.desc()).all()

    if fga.enabled():
        if not is_manager:
            visible = set(fga.list_objects(fga.user_ref(current_user.username), "viewer", "document"))
            docs = [d for d in docs if str(d.id) in visible]
            if not is_member and not docs:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
        # manager → see all (no filter)
    else:
        # Legacy path: workspace membership required; confined roles are repo-scoped.
        if not is_member:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
        visible_repos = accessible_repo_ids(db, workspace, current_user)
        if visible_repos is not None:
            allowed = set(visible_repos)
            docs = [d for d in docs if d.repository_id is None or d.repository_id in allowed]

    return DocumentListResponse(
        documents=[DocumentResponse.model_validate(d) for d in docs],
        total=len(docs),
    )


def _derive_doc_status(doc: Document, has_pending_review: bool) -> str:
    """Single display status for the Documents listing (Ramanaos Redesign).

    Precedence: approved > in_review > indexed > draft. `in_review` covers the human
    readiness gate, a pending sign-off, and any outstanding reviewer request; `indexed`
    is an uploaded doc that finished parsing/ingestion."""
    readiness = (doc.readiness or "").lower()
    signoff = (doc.signoff_status or "").lower()
    if readiness == "agent_ready" or signoff == "approved":
        return "approved"
    if readiness == "in_review" or signoff == "pending" or has_pending_review:
        return "in_review"
    if (doc.parse_status or "").lower() == "ready":
        return "indexed"
    return "draft"


@router.get("/documents/listing", response_model=DocumentListingResponse)
async def list_workspace_documents_enriched(
    slug: str,
    include_archived: bool = Query(False, description="Include superseded/deprecated documents"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Enriched Documents listing for the browse UI (Ramanaos Redesign) — owner,
    comment count, reviewers and a derived status joined in, in `updated_at DESC` order.

    Visibility mirrors ``list_workspace_documents`` exactly (grant-based under FGA, legacy
    membership otherwise). Kept as a separate endpoint so the shared ``DocumentResponse``
    used across the app is untouched."""
    from ..rbac import fga

    workspace, is_member, is_manager = _ws_access(slug, db, current_user)

    query = db.query(Document).filter(Document.workspace_id == workspace.id)
    if not include_archived:
        query = query.filter(Document.context_status == ContextStatus.active)
    docs = query.order_by(Document.updated_at.desc()).all()

    if fga.enabled():
        if not is_manager:
            visible = set(fga.list_objects(fga.user_ref(current_user.username), "viewer", "document"))
            docs = [d for d in docs if str(d.id) in visible]
            if not is_member and not docs:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    else:
        if not is_member:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
        visible_repos = accessible_repo_ids(db, workspace, current_user)
        if visible_repos is not None:
            allowed = set(visible_repos)
            docs = [d for d in docs if d.repository_id is None or d.repository_id in allowed]

    doc_ids = [d.id for d in docs]
    if not doc_ids:
        return DocumentListingResponse(documents=[], total=0, waiting_on_me=0)

    # ── Batched enrichment (no N+1) ────────────────────────────────────────
    # Owners: author_id -> (username, avatar_url)
    author_ids = {d.author_id for d in docs if d.author_id}
    owners: dict = {}
    if author_ids:
        for u in db.query(User.id, User.username, User.avatar_url).filter(User.id.in_(author_ids)).all():
            owners[u.id] = (u.username, u.avatar_url)

    # Comment counts: document_id -> count
    comment_counts: dict = dict(
        db.query(DocumentComment.document_id, func.count(DocumentComment.id))
        .filter(DocumentComment.document_id.in_(doc_ids))
        .group_by(DocumentComment.document_id)
        .all()
    )

    # Reviewers: document_id -> [(username, status)]
    reviewers_by_doc: dict = {}
    pending_by_doc: dict = {}   # document_id -> bool (any pending reviewer)
    review_rows = (
        db.query(DocumentReview.document_id, User.username, DocumentReview.status, DocumentReview.reviewer_id)
        .join(User, User.id == DocumentReview.reviewer_id)
        .filter(DocumentReview.document_id.in_(doc_ids))
        .all()
    )
    waiting_on_me = 0
    _waiting_doc_ids: set = set()
    for did, uname, rstatus, reviewer_id in review_rows:
        sval = rstatus.value if hasattr(rstatus, "value") else str(rstatus)
        reviewers_by_doc.setdefault(did, []).append(DocumentReviewerRef(username=uname, status=sval))
        if sval == ReviewStatus.PENDING.value:
            pending_by_doc[did] = True
            if reviewer_id == current_user.id:
                _waiting_doc_ids.add(did)
    waiting_on_me = len(_waiting_doc_ids)

    # Spec progress (PRD views): open threads, the proposed revision's author, linked issues, ACs.
    from ..services.comment_threads import open_thread_counts
    from ..models.reference import issue_document_table as _idt
    from ..models.document import AcceptanceCriterion, SpecSection, ACStatus
    open_threads = open_thread_counts(db, doc_ids)
    draft_ids = {d.draft_revision_id for d in docs if getattr(d, "draft_revision_id", None)}
    draft_by: dict = {}
    if draft_ids:
        for rid, uname in (db.query(DocumentRevision.id, User.username)
                           .join(User, User.id == DocumentRevision.editor_id)
                           .filter(DocumentRevision.id.in_(draft_ids)).all()):
            draft_by[rid] = uname
    issue_counts: dict = {}
    for did, istate, n in (db.query(_idt.c.document_id, Issue.state, func.count(Issue.id))
                           .join(Issue, Issue.id == _idt.c.issue_id)
                           .filter(_idt.c.document_id.in_(doc_ids))
                           .group_by(_idt.c.document_id, Issue.state).all()):
        tot, closed = issue_counts.get(did, (0, 0))
        is_closed = (istate.value if hasattr(istate, "value") else str(istate)) == "closed"
        issue_counts[did] = (tot + n, closed + (n if is_closed else 0))
    ac_counts: dict = {}
    for did, astatus, n in (db.query(SpecSection.document_id, AcceptanceCriterion.status, func.count(AcceptanceCriterion.id))
                            .join(AcceptanceCriterion, AcceptanceCriterion.section_id == SpecSection.id)
                            .filter(SpecSection.document_id.in_(doc_ids))
                            .group_by(SpecSection.document_id, AcceptanceCriterion.status).all()):
        tot, met = ac_counts.get(did, (0, 0))
        done = (astatus.value if hasattr(astatus, "value") else str(astatus)) in (ACStatus.met.value, ACStatus.waived.value)
        ac_counts[did] = (tot + n, met + (n if done else 0))

    # Stages: one workspace stage list, resolved per doc (no per-row query).
    from ..services import document_lifecycle as _lifecycle
    _stages = _lifecycle.list_stages(db, workspace.id)
    db.commit()   # persist the default stages if this was the workspace's first look

    rows = []
    for d in docs:
        owner_username, owner_avatar = owners.get(d.author_id, (None, None))
        rows.append(DocumentListingRow(
            stage=_lifecycle.effective_stage(db, d, _stages),
            id=d.id,
            title=d.title,
            updated_at=d.updated_at,
            status=_derive_doc_status(d, pending_by_doc.get(d.id, False)),
            category_name=getattr(getattr(d, "category", None), "name", None),
            category_slug=getattr(getattr(d, "category", None), "slug", None),
            owner_username=owner_username,
            owner_avatar_url=owner_avatar,
            comment_count=comment_counts.get(d.id, 0),
            reviewers=reviewers_by_doc.get(d.id, []),
            parse_status=d.parse_status,   # None = authored spec; set = uploaded knowledge (atlas #654)
            readiness=getattr(d.readiness, "value", d.readiness),
            open_threads=open_threads.get(d.id, 0),
            draft_by=draft_by.get(getattr(d, "draft_revision_id", None)),
            issues_total=issue_counts.get(d.id, (0, 0))[0],
            issues_closed=issue_counts.get(d.id, (0, 0))[1],
            acs_total=ac_counts.get(d.id, (0, 0))[0],
            acs_met=ac_counts.get(d.id, (0, 0))[1],
            waiting_on_me=d.id in _waiting_doc_ids,
        ))

    return DocumentListingResponse(documents=rows, total=len(rows), waiting_on_me=waiting_on_me)


def _seed_content_from_sections(sections: list[dict]) -> tuple[dict, str, str]:
    """Build the first revision's body from a document type's structure — so a New-Document author
    opens a doc that STARTS WITH the type's headings (+ author guidance), matching the Types "Starts
    with" preview. Returns (content_json, content_html, content_text). Standard TipTap nodes only
    (heading / paragraph / text), so it renders in the editor and the read surface alike."""
    import html as _html
    content: list[dict] = []
    html_parts: list[str] = []
    text_parts: list[str] = []

    def emit(nodes: list[dict], level: int) -> None:
        for s in nodes:
            title = (s.get("title") or "").strip()
            if not title:
                continue
            lvl = min(max(level, 1), 6)
            content.append({"type": "heading", "attrs": {"level": lvl},
                            "content": [{"type": "text", "text": title}]})
            html_parts.append(f"<h{lvl}>{_html.escape(title)}</h{lvl}>")
            text_parts.append(f"{'#' * lvl} {title}")
            hint = (s.get("hint") or "").strip()
            if hint:
                content.append({"type": "paragraph", "content": [{"type": "text", "text": hint}]})
                html_parts.append(f"<p>{_html.escape(hint)}</p>")
                text_parts.append(hint)
            else:
                content.append({"type": "paragraph"})
            if s.get("children"):
                emit(s["children"], level + 1)

    emit(sections, 2)
    return {"type": "doc", "content": content}, "".join(html_parts), "\n\n".join(text_parts)


@router.post("/documents", response_model=DocumentResponse, status_code=status.HTTP_201_CREATED)
async def create_workspace_document(
    slug: str,
    data: DocumentCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a workspace-level document, independent of any project (docs decoupling #421).

    The doc gets workspace_id set and the FGA document.workspace edge, so grant-based access
    (workspace doc-space grants, owner/admin management) resolves. repository_id stays null.
    Creators: workspace members, or a non-member holding a docs_editor grant on the workspace."""
    from ..rbac import fga

    workspace, is_member, is_manager = _ws_access(slug, db, current_user)
    may_create = (
        is_member
        or (fga.enabled() and fga.check(fga.user_ref(current_user.username), "docs_editor", fga.ws(slug)))
    )
    if not may_create:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    folder_id = data.folder_id
    # A folder, if given, must be a workspace-level folder in THIS workspace.
    if folder_id is not None:
        folder = db.query(Folder).filter(
            Folder.id == folder_id, Folder.workspace_id == workspace.id,
        ).first()
        if not folder:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                                detail="Folder not found in this workspace")

    # Editorial TYPE (category) + retrieval bucket. New Document picks a type from the active set;
    # honoring it here mirrors the repo endpoint so the workspace path is not a second-class citizen.
    from ..services import document_categories, context_taxonomy, document_template
    try:
        category = document_categories.resolve(
            db, workspace.id, category=data.category, category_id=data.category_id)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    try:
        if data.context_type:
            ctype = context_taxonomy.coerce_type(data.context_type)
        elif category is not None:
            ctype = category.default_context_type
        else:
            ctype = context_taxonomy.coerce_type("durable_knowledge")
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    # Seed the body from the type's structure when the caller sent an empty doc and a type is known,
    # so the document opens with exactly the sections the type declares ("Starts with …").
    content_json = data.content_json or {"type": "doc", "content": []}
    content_html = data.content_html or ""
    content_text = data.content_text or ""
    body_is_empty = (not content_json.get("content")) and not content_html.strip() and not content_text.strip()
    if category is not None and body_is_empty:
        _slug_used, _sections = document_template.resolve_sections(db, category.slug, workspace=workspace)
        if _sections:
            content_json, content_html, content_text = _seed_content_from_sections(_sections)

    document = Document(
        title=data.title,
        workspace_id=workspace.id,
        repository_id=None,
        author_id=current_user.id,
        folder_id=folder_id,
        context_type=ctype,
        category_id=category.id if category else None,
    )
    db.add(document)
    db.flush()

    try:  # FGA: author + folder placement AND the workspace home edge. No-op while off.
        fga.set_document_placement(document.id, current_user.username, folder_id=folder_id)
        fga.set_document_workspace(document.id, workspace.slug)
    except Exception:
        pass

    # Every authored document has an initial v0, including empty documents.
    revision = DocumentRevision(
        document_id=document.id,
        revision_number=0,
        editor_id=current_user.id,
        title=data.title,
        content_json=content_json,
        content_html=content_html,
        content_text=content_text,
        summary=data.summary or "Initial revision",
    )
    db.add(revision)
    db.flush()
    document.current_revision_id = revision.id

    db.commit()
    db.refresh(document)

    return DocumentResponse.model_validate(document)


def _title_from_filename(name: str) -> str:
    base = (name or "").rsplit("/", 1)[-1].rsplit(".", 1)[0].replace("_", " ").replace("-", " ").strip()
    return (base or "Uploaded document")[:255]


def _ensure_uploads_folder(db: Session, workspace, current_user) -> str:
    """Resolve-or-create the workspace's root-level "Uploads" folder (atlas #650) so chat uploads don't
    clutter the library root. Idempotent — returns the folder id."""
    existing = (db.query(Folder)
                .filter(Folder.workspace_id == workspace.id, Folder.parent_id.is_(None),
                        Folder.name == "Uploads").first())
    if existing:
        return str(existing.id)
    from ..rbac import fga
    new_id = uuid.uuid4()
    folder = Folder(id=new_id, workspace_id=workspace.id, repository_id=None, parent_id=None,
                    name="Uploads", path=_ws_folder_path(db, workspace.id, None, "Uploads", new_id))
    db.add(folder); db.flush()
    try:
        fga.set_folder_workspace(folder.id, workspace.slug, parent_id=None)
    except Exception:
        pass
    return str(new_id)


def _enqueue_parse(document_id, parser: str = None) -> None:
    """Enqueue the async parse (atlas #649). ``parser`` optionally overrides the workspace default
    ('docling'|'ai', #652). Best-effort — a broker hiccup leaves the doc in `parsing`; a re-parse recovers it."""
    try:
        from ..tasks.doc_parse_tasks import parse_document_task
        parse_document_task.delay(str(document_id), parser)
    except Exception:
        logger.warning("could not enqueue parse for document %s", document_id, exc_info=True)


@router.post("/documents/from-upload", status_code=status.HTTP_201_CREATED)
async def ingest_upload_as_document(
    slug: str,
    file: UploadFile = File(...),
    folder_id: Optional[str] = Form(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Ingest an uploaded file (.md/.html/.pdf/.docx) into a workspace reference Document (atlas #623/#649).
    ASYNC: we store the ORIGINAL, create the Document in a ``parsing`` state, and enqueue a worker that
    normalizes it to markdown (Docling parse-svc, local fallback) off the request path — the response
    returns immediately. The composer polls ``/documents/{id}/parse-status`` and attaches the doc as a
    ``reference_document_id`` once ready. Unparseable types get a 415 so the caller falls back to a plain
    file upload (chip only); oversize uploads get a 413."""
    from ..core.config import settings
    from ..services import doc_import

    contents = await file.read()
    name = file.filename or "upload"
    ext = ("." + name.rsplit(".", 1)[-1].lower()) if "." in name else ""
    if ext not in doc_import.SUPPORTED_EXTS:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"Can't read '{ext or name}' as text. Readable types: {', '.join(doc_import.SUPPORTED_EXTS)}",
        )
    if len(contents) > settings.DOC_UPLOAD_MAX_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File too large — the limit is {settings.DOC_UPLOAD_MAX_BYTES // (1024 * 1024)} MB.",
        )

    workspace = get_workspace_or_404(slug, db, current_user)

    # Destination folder: an explicit folder_id wins; else the shared "Uploads" folder (#650) so chat
    # uploads don't clutter the library root.
    target_folder = folder_id or _ensure_uploads_folder(db, workspace, current_user)

    # Create the Document in a `parsing` state (placeholder revision — nobody sees it until the parse
    # publishes the markdown), then store the original blob and enqueue the async parse.
    data = DocumentCreate(
        title=_title_from_filename(name),
        folder_id=target_folder,
        content_text="",
        content_json={"type": "doc", "format": "markdown", "source": "", "parsing": True},
        content_html="",
        summary=f"Uploaded file: {name}",
    )
    resp = await create_workspace_document(slug, data, db, current_user)
    doc = db.query(Document).filter(Document.id == resp.id).first()

    key = make_key(f"uploads/ws/{doc.workspace_id}", f"{doc.id}/{name}")
    blob_store.put_bytes(key, contents, file.content_type or "application/octet-stream")
    doc.source_file = {
        "blob_key": key, "name": name, "mime": file.content_type,
        "size": len(contents), "status": "parsing",
    }
    db.commit()

    _enqueue_parse(doc.id)
    return {"id": str(doc.id), "title": doc.title, "status": "parsing"}


@router.get("/documents/{document_id}/parse-status")
async def document_parse_status(
    slug: str, document_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Poll an uploaded doc's parse state (atlas #649): {status: parsing|ready|failed, error?}. A doc with
    no source_file (authored, not uploaded) reports ``ready``."""
    workspace = get_workspace_or_404(slug, db, current_user)
    doc = (db.query(Document)
           .filter(Document.id == document_id, Document.workspace_id == workspace.id).first())
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    sf = doc.source_file or {}
    return {"id": str(doc.id), "status": sf.get("status", "ready"), "error": sf.get("error")}


@router.post("/documents/{document_id}/reparse", status_code=status.HTTP_202_ACCEPTED)
async def reparse_document(
    slug: str, document_id: str,
    parser: Optional[str] = Query(None, description="Override the workspace default: 'docling' or 'ai'"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Re-run the async parse on the stored original (atlas #649). ``parser`` overrides the workspace
    default for this run (#652) — e.g. 'ai' to reparse a code/scanned PDF with Claude. 409 if the doc
    wasn't ingested from an upload (no original to re-parse)."""
    if parser is not None and parser not in ("docling", "ai"):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail="parser must be 'docling' or 'ai'")
    workspace = get_workspace_or_404(slug, db, current_user)
    doc = (db.query(Document)
           .filter(Document.id == document_id, Document.workspace_id == workspace.id).first())
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    sf = dict(doc.source_file or {})
    if not sf.get("blob_key"):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="This document wasn't created from an uploaded file.")
    sf["status"] = "parsing"; sf["error"] = None
    doc.source_file = sf
    db.commit()
    _enqueue_parse(doc.id, parser)
    return {"id": str(doc.id), "status": "parsing", "parser": parser}


# ── Business profile (atlas #656): company context that grounds glossary seeding ──────────────

class _BusinessProfileBody(BaseModel):
    website: Optional[str] = None
    summary: str = ""


class _ResearchBody(BaseModel):
    website: str


class _SeedGlossaryBody(BaseModel):
    summary: Optional[str] = None   # the current (edited) summary; falls back to the saved profile


# SYNC def on purpose: the blocking website-fetch + LLM run in FastAPI's threadpool
# so they never block the event loop.
@router.post("/business-profile/research")
def research_business_profile(
    slug: str, body: _ResearchBody,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Fetch the given company website + AI-summarise the business (a DRAFT the human edits + saves via
    PUT). Owner/admin only. The fetch is SSRF-guarded (public http(s) hosts only)."""
    workspace, _is_member, is_manager = _ws_access(slug, db, current_user)
    if not (is_manager or getattr(current_user, "is_superadmin", False)):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only the workspace owner, an admin, or a platform superadmin can research the business profile")
    from ..services import business_profile as bp
    try:
        summary = bp.research(db, workspace.id, body.website)
    except bp.BusinessProfileError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))
    return {"website": (body.website or "").strip(), "summary": summary}


@router.put("/business-profile")
async def set_business_profile(
    slug: str, body: _BusinessProfileBody,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Save the workspace's business profile (owner/admin). {website, summary} — grounds glossary
    seeding."""
    workspace, _is_member, is_manager = _ws_access(slug, db, current_user)
    if not (is_manager or getattr(current_user, "is_superadmin", False)):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only the workspace owner, an admin, or a platform superadmin can set the business profile")
    workspace.business_profile = {
        "website": (body.website or "").strip() or None,
        "summary": (body.summary or "").strip(),
    }
    db.commit()
    return workspace.business_profile


@router.post("/business-profile/seed-glossary")
def seed_glossary_from_business(
    slug: str, body: _SeedGlossaryBody,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Seed the workspace glossary from the CONFIRMED business summary (atlas #657) — extract key terms
    and upsert them as **suggested** term definitions (a human verifies each in the Glossary). Owner/admin;
    sync (blocking LLM in threadpool). Uses the passed summary (current edit) or the saved profile's."""
    workspace, _is_member, is_manager = _ws_access(slug, db, current_user)
    if not (is_manager or getattr(current_user, "is_superadmin", False)):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only the workspace owner, an admin, or a platform superadmin can seed the glossary")
    summary = ((body.summary or "").strip()
               or ((workspace.business_profile or {}).get("summary") or "").strip())
    if not summary:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="No business summary to seed from — research and save one first.")
    from ..services import business_profile as bp, semantica_ingest
    from ..models.term_definition import TermDefinition
    try:
        terms = bp.extract_glossary_terms(db, workspace.id, summary)
    except bp.BusinessProfileError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))
    created, updated, out = 0, 0, []
    for t in terms:
        tid = semantica_ingest.term_id_for(str(workspace.id), t["term"])
        d = (db.query(TermDefinition)
             .filter(TermDefinition.workspace_id == workspace.id, TermDefinition.term_id == tid).first())
        if d is None:
            db.add(TermDefinition(workspace_id=workspace.id, term_id=tid, label=t["term"][:200],
                                  definition=t["definition"], status="suggested", authored_by=current_user.id))
            created += 1
        elif d.status != "verified":   # never clobber a human-verified definition
            d.definition = t["definition"]; d.authored_by = current_user.id; updated += 1
        out.append({"term": t["term"], "term_id": tid})
    db.commit()
    return {"created": created, "updated": updated, "terms": out}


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


@router.get("/specs-overview")
async def workspace_specs_overview(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Workspace-wide spec rollup — one row per active spec across ALL the workspace's projects PLUS
    the repo-less workspace specs — with the same governed columns as the repo Specs board
    (readiness · AC coverage · done · quality · updated) plus owner/repo so each row links to its
    doc. This is what lets the workspace Documents page carry the portfolio view the per-repo Specs
    tab used to provide."""
    from ..models.document import SpecSection, AcceptanceCriterion, ACStatus, ContextStatus
    from ..models.spec_quality_score import SpecQualityScore
    from ..services import requirements_coverage

    ws = get_workspace_or_404(slug, db, current_user)

    # Projects the caller can see in this workspace + owners (for building each row's doc link).
    visible = accessible_repo_ids(db, ws, current_user)
    if visible is not None and not visible:
        repo_rows = []
    else:
        rq = (
            db.query(Repository, User.username)
            .join(User, Repository.owner_id == User.id)
            .filter(Repository.workspace_id == ws.id)
        )
        if visible is not None:
            rq = rq.filter(Repository.id.in_(visible))
        repo_rows = rq.all()
    owner_by_repo = {r.id: username for (r, username) in repo_rows}
    name_by_repo = {r.id: r.name for (r, _u) in repo_rows}
    repo_ids = list(owner_by_repo.keys())

    # Active specs: repo-bound (in a visible project) OR repo-less workspace specs.
    conds = [(Document.workspace_id == ws.id) & (Document.repository_id.is_(None))]
    if repo_ids:
        conds.append(Document.repository_id.in_(repo_ids))
    docs = (
        db.query(Document)
        .filter(Document.context_status == ContextStatus.active, or_(*conds))
        .order_by(Document.updated_at.desc())
        .all()
    )
    if not docs:
        return []
    doc_ids = [d.id for d in docs]

    # AC coverage (met/total) + quality aggregate — repo-agnostic over the whole set.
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

    # Coverage % is computed per-repo; merge across projects (repo-less specs → None).
    pct_done: dict = {}
    by_repo: dict = {}
    for d in docs:
        if d.repository_id is not None:
            by_repo.setdefault(d.repository_id, []).append(d)
    for rid, rdocs in by_repo.items():
        try:
            pct_done.update(requirements_coverage.pct_done_by_document(db, rid, rdocs))
        except Exception:  # best-effort — one repo's coverage hiccup shouldn't blank the board
            pass

    out = []
    for d in docs:
        cnt = q_cnt.get(d.id, 0)
        out.append({
            "id": str(d.id),
            "title": d.title,
            "readiness": d.readiness.value if hasattr(d.readiness, "value") else d.readiness,
            "is_locked": bool(d.is_locked),
            "ac_met": ac_met.get(d.id, 0),
            "ac_total": ac_total.get(d.id, 0),
            "pct_done": pct_done.get(str(d.id)),
            "quality_aggregate": round(q_sum[d.id] / cnt) if cnt else None,
            "updated_at": d.updated_at.isoformat() if d.updated_at else None,
            "repository_id": str(d.repository_id) if d.repository_id else None,
            "owner": owner_by_repo.get(d.repository_id),
            "repo": name_by_repo.get(d.repository_id),
        })
    return out


@router.get("/documents/{doc_id}", response_model=DocumentDetailResponse)
async def workspace_document(
    slug: str,
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Read any workspace document the caller may see, with its current revision + revision history.
    Serves EVERY doc homed in this workspace — repo-bound OR repo-less — so the Documents hub can
    open anything it lists (atlas #437); the earlier repo-less-only filter 404'd repo-bound docs
    the hub surfaced. Access is grant-based, consistent with the documents list: owner/admin see
    all; others need an FGA grant (doc-space grant, per-doc/folder share, workspace-public, or
    authorship); FGA off → workspace membership."""
    workspace, is_member, is_manager = _ws_access(slug, db, current_user)
    document = (
        db.query(Document)
        .filter(Document.id == doc_id, Document.workspace_id == workspace.id)
        .first()
    )
    if not document:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")

    if not is_manager:
        from ..rbac import fga
        if fga.enabled():
            if not fga.check(fga.user_ref(current_user.username), "viewer", fga.doc(document.id)):
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
        elif not is_member:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    resp = DocumentDetailResponse.model_validate(document)
    # Resolve repo coordinates for repo-bound docs so the workspace Documents UI can reuse the
    # repo-keyed doc actions (share/plan/coverage/release/readiness/comments/…) — atlas #449.
    if document.repository_id:
        repo_row = (
            db.query(Repository.name, User.username)
            .join(User, Repository.owner_id == User.id)
            .filter(Repository.id == document.repository_id)
            .first()
        )
        if repo_row:
            resp.repo, resp.owner = repo_row[0], repo_row[1]
    if document.current_revision_id:
        revision = db.query(DocumentRevision).filter(
            DocumentRevision.id == document.current_revision_id,
        ).first()
        if revision:
            resp.current_revision = DocumentRevisionResponse.model_validate(revision)
    # Expose the open draft's body so a repo-less spec's Spec tab can render the staged next version
    # (chat edits stage a draft; publish/discard live in the chat) — atlas.
    if getattr(document, "draft_revision_id", None):
        draft_rev = db.query(DocumentRevision).filter(
            DocumentRevision.id == document.draft_revision_id).first()
        if draft_rev:
            resp.draft_revision = DocumentRevisionResponse.model_validate(draft_rev)
    # Flag each revision live/draft so the History panel can badge them and gate revert (mirrors the
    # repo document GET). Without these the workspace History showed no live/draft markers.
    _cur_id = document.current_revision_id
    _draft_id = getattr(document, "draft_revision_id", None)
    resp.revisions = []
    for r in db.query(DocumentRevision).options(
        joinedload(DocumentRevision.editor)   # populate editor_username without an N+1 per revision
    ).filter(
        DocumentRevision.document_id == document.id,
    ).order_by(DocumentRevision.revision_number.desc()).all():
        item = DocumentRevisionSummaryResponse.model_validate(r)
        item.is_live = (r.id == _cur_id)
        item.is_draft = (_draft_id is not None and r.id == _draft_id)
        resp.revisions.append(item)
    from ..services import document_lifecycle as _lifecycle
    _lifecycle.enrich_revisions(db, document, resp.revisions)
    resp.stage = _lifecycle.effective_stage(db, document)
    db.commit()   # persists lazily-seeded default stages/labels on first view
    return resp


@router.post("/documents/{doc_id}/glossary-check")
async def ws_glossary_check_document(
    slug: str, doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Check a workspace document against the authored glossary (atlas #688) — repo-less-friendly twin
    of the repo-scoped endpoint. Files coined-synonym + contradiction findings as open questions."""
    from ..services import glossary_check
    workspace, is_member, is_manager = _ws_access(slug, db, current_user)
    document = db.query(Document).filter(Document.id == doc_id,
                                         Document.workspace_id == workspace.id).first()
    if not document:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    findings = glossary_check.check_document(db, document, workspace.id, workspace_slug=slug)
    filed = glossary_check.file_findings(db, document, findings)
    return {"findings": findings, "filed": filed}


@router.post("/documents/{doc_id}/glossary-propose-terms")
async def ws_glossary_propose_terms(
    slug: str, doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Propose glossary definitions for novel domain terms this workspace doc introduces (atlas #689)."""
    from ..services import glossary_authoring
    workspace, is_member, is_manager = _ws_access(slug, db, current_user)
    document = db.query(Document).filter(Document.id == doc_id,
                                         Document.workspace_id == workspace.id).first()
    if not document:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    proposed = glossary_authoring.propose_terms(db, document, workspace.id, actor_id=current_user.id)
    return {"proposed": proposed, "count": len(proposed)}


# ── Draft version workflow for repo-less workspace specs (chat edits → draft → publish) ──


class PublishRequest(BaseModel):
    # Optional human rationale for THIS published version — the "why" (e.g. "Deferred billing to Q4,
    # cut scope for the pilot"). Stored as the published revision's summary, REPLACING the auto/AI-worded
    # one so Version history shows the author's intent, not just a diff description. Blank/omitted → keep
    # the draft's existing summary (atlas — prompt-for-rationale-on-publish). Capped to summary's 500.
    summary: Optional[str] = Field(None, max_length=500)


@router.post("/documents/{doc_id}/publish", response_model=DocumentRevisionResponse)
async def publish_workspace_draft(
    slug: str, doc_id: str,
    body: Optional[PublishRequest] = None,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Publish the working draft of a workspace (repo-less) spec: promote the staged draft revision to
    the live/current version. THIS is when the KB/agents/readiness catch up (reindex + re-extract).
    400 when there's no open draft. The repo-less twin of the repo ``/publish`` (no owner/repo route).

    An optional ``summary`` in the body records the human's rationale for this version and becomes the
    published revision's summary (the "why", shown in Version history)."""
    _workspace, document = _ws_doc_or_403(slug, doc_id, db, current_user, need_edit=True)
    document = lock_document(db, document)
    if getattr(document, "is_locked", False):
        raise HTTPException(status_code=423,
                            detail="Document is locked — unlock it first to make changes.")
    if not document.draft_revision_id:
        raise HTTPException(status_code=400,
                            detail="No draft to publish — make an edit in the draft first.")
    draft = db.query(DocumentRevision).filter(
        DocumentRevision.id == document.draft_revision_id).first()
    if draft is None:
        document.draft_revision_id = None
        db.commit()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Draft revision not found.")

    prepare_publish(db, document, draft)
    rationale = ((body.summary if body else None) or "").strip()
    if rationale:  # the human's "why" becomes this version's summary, replacing the AI-worded one
        draft.summary = rationale[:500]
    document.current_revision_id = draft.id
    document.draft_revision_id = None
    try:  # the draft is now live — rebuild retrieval chunks (best-effort)
        from ..services import chunking
        chunking.reindex_document(db, document)
    except Exception:  # pragma: no cover
        pass
    db.commit()
    db.refresh(draft)
    try:  # re-decompose / score / structure / embed the newly-live content (best-effort)
        from .documents import (_schedule_spec_extraction, _schedule_spec_scoring,
                                 _schedule_spec_structure, _schedule_doc_embedding)
        _schedule_spec_extraction(document.id)
        _schedule_spec_scoring(document.id)
        _schedule_spec_structure(document.id)
        _schedule_doc_embedding(document.id)
    except Exception:  # pragma: no cover
        pass
    return DocumentRevisionResponse.model_validate(draft)


class WorkspaceRevisionCreate(BaseModel):
    """A direct human edit from the block editor (documentation.ai-style WYSIWYG). ``draft=True`` stages
    into the single working draft (overwritten in place) so autosave never mints a revision per
    keystroke — Publish then promotes it. A live save (default) creates the new current revision. Mirrors
    the repo ``DocumentRevisionCreate`` contract, minus the section-splice fields (whole-doc edits here)."""
    title: Optional[str] = None
    content_text: Optional[str] = None
    content_html: Optional[str] = None
    content_json: Optional[dict] = None
    summary: Optional[str] = Field(None, max_length=500)
    draft: bool = False
    base_revision_number: Optional[int] = Field(None, ge=0)


@router.post("/documents/{doc_id}/revisions", response_model=DocumentRevisionResponse,
             status_code=status.HTTP_201_CREATED)
async def create_workspace_revision(
    slug: str, doc_id: str, rev_data: WorkspaceRevisionCreate,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Create a revision for a workspace (repo-less) document from a direct human edit — the repo-less
    twin of the repo ``POST /documents/{doc_id}/revisions``. Editor access required; 423 when the doc is
    locked. ``draft=True`` overwrites the single working draft (autosave) without touching the live
    version or the KB; a live save creates the new current revision and refreshes retrieval + readiness
    so the content an agent reads stays in lock-step with what the human wrote."""
    _workspace, document = _ws_doc_or_403(slug, doc_id, db, current_user, need_edit=True)
    document = lock_document(db, document)
    base_number = source_number(db, document, rev_data.base_revision_number)
    if getattr(document, "is_locked", False):
        raise HTTPException(status_code=423,
                            detail="Document is locked — unlock it first to make changes.")

    last = (db.query(DocumentRevision)
            .filter(DocumentRevision.document_id == document.id)
            .order_by(DocumentRevision.revision_number.desc()).first())
    next_num = (last.revision_number if last else 0) + 1
    summary = (rev_data.summary or "").strip()[:500] or "Edited in the document editor"

    # Draft mode: stage into the single working draft row (overwrite in place) — no live/KB change.
    if rev_data.draft:
        draft = (db.query(DocumentRevision)
                 .filter(DocumentRevision.id == document.draft_revision_id).first()
                 if document.draft_revision_id else None)
        if draft is not None:
            if rev_data.base_revision_number is not None:
                draft.base_revision_number = base_number
            draft.title = document.title
            draft.content_json = rev_data.content_json
            draft.content_html = rev_data.content_html
            draft.content_text = rev_data.content_text
            draft.summary = summary
            draft.editor_id = current_user.id
        else:
            draft = DocumentRevision(
                document_id=document.id, revision_number=next_num,
                base_revision_number=base_number,
                editor_id=current_user.id, title=document.title,
                content_json=rev_data.content_json, content_html=rev_data.content_html,
                content_text=rev_data.content_text, summary=summary,
            )
            db.add(draft); db.flush()
            document.draft_revision_id = draft.id
        db.commit(); db.refresh(draft)
        return DocumentRevisionResponse.model_validate(draft)

    # Live save: a new current revision. Rebuild retrieval chunks + re-run readiness (best-effort).
    revision = DocumentRevision(
        document_id=document.id, revision_number=next_num,
        base_revision_number=base_number,
        editor_id=current_user.id, title=document.title,
        content_json=rev_data.content_json, content_html=rev_data.content_html,
        content_text=rev_data.content_text, summary=summary,
    )
    db.add(revision); db.flush()
    document.current_revision_id = revision.id
    try:
        from ..services import chunking
        chunking.reindex_document(db, document)
    except Exception:  # pragma: no cover
        pass
    db.commit(); db.refresh(revision)
    try:
        from .documents import (_schedule_spec_extraction, _schedule_spec_scoring,
                                 _schedule_spec_structure, _schedule_doc_embedding)
        _schedule_spec_extraction(document.id)
        _schedule_spec_scoring(document.id)
        _schedule_spec_structure(document.id)
        _schedule_doc_embedding(document.id)
    except Exception:  # pragma: no cover
        pass
    return DocumentRevisionResponse.model_validate(revision)


@router.post("/documents/{doc_id}/collab-token")
async def mint_workspace_collab_token(
    slug: str, doc_id: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """A short-lived pass to edit this workspace (repo-less) document live with others — the twin of the
    repo ``POST /documents/{doc_id}/collab-token``. Editors only; 403 when real-time editing is switched off
    (``COLLAB_EDIT_ENABLED`` / ``HOCUSPOCUS_URL``), so the editor falls back to single-person editing."""
    from ..core.config import settings
    from ..core.security import create_collab_token
    if not settings.COLLAB_EDIT_ENABLED or not settings.HOCUSPOCUS_URL:
        raise HTTPException(status_code=403, detail="Real-time collaboration is not enabled")
    _workspace, document = _ws_doc_or_403(slug, doc_id, db, current_user, need_edit=True)
    token = create_collab_token(current_user.id, doc_id=str(document.id),
                                name=current_user.username, role="editor")
    return {
        "token": token,
        "url": settings.HOCUSPOCUS_URL,
        "room": str(document.id),
        "user": {"id": str(current_user.id), "name": current_user.username},
        "collaboration_mode": getattr(document, "collaboration_mode", None),
    }


@router.delete("/documents/{doc_id}/draft", status_code=status.HTTP_204_NO_CONTENT)
async def discard_workspace_draft(
    slug: str, doc_id: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Discard the working draft of a workspace spec: drop the staged revision, live version untouched.
    Idempotent — 204 even when there's no open draft."""
    _workspace, document = _ws_doc_or_403(slug, doc_id, db, current_user, need_edit=True)
    document = lock_document(db, document)
    draft_id = document.draft_revision_id
    if draft_id:
        document.draft_revision_id = None
        db.flush()
        db.query(DocumentRevision).filter(
            DocumentRevision.id == draft_id,
            DocumentRevision.document_id == document.id).delete(synchronize_session=False)
        db.commit()
    return None


class PublishSectionsRequest(BaseModel):
    # Section keys (from GET .../draft/section-diff) the human accepts; everything else keeps the live
    # version. Empty list → merge nothing (live unchanged), which still consumes the draft.
    accepted: list[str] = []
    # Optional human rationale for this merge → the new revision's summary (the "why", in Version
    # history). Blank/omitted → the auto "Merged N section(s)" summary (atlas).
    summary: Optional[str] = Field(None, max_length=500)


def _rev_text(db: Session, rev_id) -> str:
    if not rev_id:
        return ""
    rev = db.query(DocumentRevision).filter(DocumentRevision.id == rev_id).first()
    return (rev.content_text if rev else "") or ""


@router.get("/documents/{doc_id}/draft/section-diff")
async def workspace_draft_section_diff(
    slug: str, doc_id: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Per-section diff of the open draft vs the live spec — the data behind the pick-and-choose merge
    UI. ``has_draft=false`` when nothing is staged. Read access is enough (no edit gate)."""
    _workspace, document = _ws_doc_or_403(slug, doc_id, db, current_user)
    if not document.draft_revision_id:
        return {"has_draft": False, "sections": []}
    from ..services import section_merge
    live = _rev_text(db, document.current_revision_id)
    draft = _rev_text(db, document.draft_revision_id)
    return {"has_draft": True, "sections": section_merge.diff_sections(live, draft)}


@router.post("/documents/{doc_id}/publish-sections", response_model=DocumentRevisionResponse)
async def workspace_publish_sections(
    slug: str, doc_id: str, body: PublishSectionsRequest,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Merge ONLY the accepted sections of the draft into the live spec (section-level publish). Applies
    each accepted section over live, leaves rejected sections as-is, writes the result as the new current
    revision, then runs the same post-publish pipeline as a full publish and consumes the draft."""
    _workspace, document = _ws_doc_or_403(slug, doc_id, db, current_user, need_edit=True)
    if getattr(document, "is_locked", False):
        raise HTTPException(status_code=423,
                            detail="Document is locked — unlock it first to make changes.")
    if not document.draft_revision_id:
        raise HTTPException(status_code=400, detail="No draft to merge — make an edit in the draft first.")
    draft = db.query(DocumentRevision).filter(
        DocumentRevision.id == document.draft_revision_id).first()
    if draft is None:
        document.draft_revision_id = None
        db.commit()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Draft revision not found.")

    from ..services import section_merge
    live_text = _rev_text(db, document.current_revision_id)
    merged = section_merge.merge_sections(live_text, draft.content_text or "", set(body.accepted or []))

    max_rev = (db.query(func.max(DocumentRevision.revision_number))
               .filter(DocumentRevision.document_id == document.id).scalar() or 0)
    _rationale = (body.summary or "").strip()
    new_rev = DocumentRevision(
        document_id=document.id, revision_number=max_rev + 1, editor_id=current_user.id,
        title=document.title,
        content_json={"type": "doc", "format": "markdown", "source": merged},
        content_html="", content_text=merged,
        summary=(_rationale[:500] if _rationale
                 else f"Merged {len(set(body.accepted or []))} section(s) from the draft"),
    )
    db.add(new_rev)
    db.flush()
    document.current_revision_id = new_rev.id
    # Consume the draft (the human made their choices; rejected changes are dropped).
    old_draft_id = document.draft_revision_id
    document.draft_revision_id = None
    db.query(DocumentRevision).filter(
        DocumentRevision.id == old_draft_id,
        DocumentRevision.document_id == document.id).delete(synchronize_session=False)
    try:  # the merged result is now live — rebuild retrieval chunks (best-effort)
        from ..services import chunking
        chunking.reindex_document(db, document)
    except Exception:  # pragma: no cover
        pass
    db.commit()
    db.refresh(new_rev)
    try:  # re-decompose / score / structure / embed the newly-live content (best-effort)
        from .documents import (_schedule_spec_extraction, _schedule_spec_scoring,
                                 _schedule_spec_structure, _schedule_doc_embedding)
        _schedule_spec_extraction(document.id)
        _schedule_spec_scoring(document.id)
        _schedule_spec_structure(document.id)
        _schedule_doc_embedding(document.id)
    except Exception:  # pragma: no cover
        pass
    return DocumentRevisionResponse.model_validate(new_rev)


@router.get("/documents/{doc_id}/revisions/{rev_id}", response_model=DocumentRevisionResponse)
async def workspace_document_revision(
    slug: str, doc_id: str, rev_id: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Full content of ONE revision of a workspace (repo-less) document — powers the History
    view/diff for a repo-less spec (the repo ``/revisions/{id}`` route's twin)."""
    _workspace, document = _ws_doc_or_403(slug, doc_id, db, current_user)
    rev = db.query(DocumentRevision).filter(
        DocumentRevision.id == rev_id, DocumentRevision.document_id == document.id).first()
    if not rev:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Revision not found")
    return DocumentRevisionResponse.model_validate(rev)


class WorkspaceRevertRequest(BaseModel):
    revision_number: int
    summary: Optional[str] = None


@router.post("/documents/{doc_id}/revert", response_model=DocumentRevisionResponse)
async def revert_workspace_document(
    slug: str, doc_id: str, body: WorkspaceRevertRequest,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Revert a workspace (repo-less) spec to a revision number — creates a NEW revision copying that
    revision's content and points current at it, so history is preserved. The repo ``/revert`` twin."""
    _workspace, document = _ws_doc_or_403(slug, doc_id, db, current_user, need_edit=True)
    if getattr(document, "is_locked", False):
        raise HTTPException(status_code=423,
                            detail="Document is locked — unlock it first to make changes.")
    target = db.query(DocumentRevision).filter(
        DocumentRevision.document_id == document.id,
        DocumentRevision.revision_number == body.revision_number).first()
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail=f"Revision #{body.revision_number} not found")
    max_rev = (db.query(func.max(DocumentRevision.revision_number))
               .filter(DocumentRevision.document_id == document.id).scalar() or 0)
    new_rev = DocumentRevision(
        document_id=document.id, revision_number=max_rev + 1, editor_id=current_user.id,
        title=target.title, content_json=target.content_json, content_html=target.content_html,
        content_text=target.content_text,
        summary=body.summary or f"Reverted to revision #{body.revision_number}")
    db.add(new_rev)
    db.flush()
    document.current_revision_id = new_rev.id
    try:  # rebuild retrieval chunks after revert (best-effort)
        from ..services import chunking
        chunking.reindex_document(db, document)
    except Exception:  # pragma: no cover
        pass
    db.commit()
    db.refresh(new_rev)
    try:  # re-decompose + re-embed the reverted content (best-effort)
        from .documents import _schedule_spec_extraction, _schedule_doc_embedding
        _schedule_spec_extraction(document.id)
        _schedule_doc_embedding(document.id)
    except Exception:  # pragma: no cover
        pass
    return DocumentRevisionResponse.model_validate(new_rev)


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


def _ws_doc_or_403(slug: str, doc_id: str, db: Session, current_user: User, *, need_edit: bool = False):
    """(workspace, document) if the caller may read (or edit) this workspace document. Manager or
    the doc author → always; else FGA viewer/editor on the doc (when on) or workspace membership
    (FGA off). Mirrors ``_ws_folder_or_403`` so the doc write endpoints share the folder auth model."""
    from ..rbac import fga
    workspace, is_member, is_manager = _ws_access(slug, db, current_user)
    document = db.query(Document).filter(
        Document.id == doc_id, Document.workspace_id == workspace.id).first()
    if not document:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    if is_manager or document.author_id == current_user.id:
        return workspace, document
    if fga.enabled():
        rel = "editor" if need_edit else "viewer"
        if fga.check(fga.user_ref(current_user.username), rel, fga.doc(document.id)):
            return workspace, document
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    if is_member:
        return workspace, document
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")


class WorkspaceDocumentUpdate(BaseModel):
    """Metadata-only patch from the workspace Documents hub — rename (title) and/or move (folder_id).
    ``folder_id`` unset = leave in place; explicit null = move to workspace root; otherwise a
    workspace-level folder id. Content edits go through the repo/editor revision flow, not here."""
    title: Optional[str] = None
    folder_id: Optional[str] = None


@router.patch("/documents/{doc_id}", response_model=DocumentResponse)
async def update_workspace_document(
    slug: str, doc_id: str, data: WorkspaceDocumentUpdate,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Rename and/or move a workspace document (edit access required). A folder move must target a
    workspace-level folder in THIS workspace (or root). (FGA folder-inheritance edges aren't
    re-pointed on move — the repo doc move behaves the same; grant management stays explicit.)"""
    workspace, document = _ws_doc_or_403(slug, doc_id, db, current_user, need_edit=True)
    update = data.model_dump(exclude_unset=True)

    if "folder_id" in update and update["folder_id"] is not None:
        folder = db.query(Folder).filter(
            Folder.id == update["folder_id"], Folder.workspace_id == workspace.id).first()
        if not folder:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                                detail="Folder not found in this workspace")

    if "title" in update and update["title"] is not None:
        title = update["title"].strip()
        if not title:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                                detail="Title cannot be empty")
        document.title = title

    if "folder_id" in update:
        document.folder_id = update["folder_id"]

    db.commit()
    db.refresh(document)
    return DocumentResponse.model_validate(document)


@router.delete("/documents/{doc_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_workspace_document(
    slug: str, doc_id: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Delete a workspace document and its revisions (edit access required).

    Governance guards mirror the repo delete, minus the "workspace-scoped" block (every doc here is
    workspace-homed, so that would forbid all deletes): a doc that is picked up by an agent, shared
    with specific users, under legal hold, or under active retention cannot be hard-deleted —
    deprecate it instead so history survives for consumers. Otherwise the doc + its revisions go."""
    from datetime import datetime, timezone as _tz
    from ..models.agent_trace import AgentRun

    _workspace, document = _ws_doc_or_403(slug, doc_id, db, current_user, need_edit=True)

    if document.legal_hold:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="Document is under legal hold and cannot be deleted — release the hold first.")
    if document.retention_until is not None and document.retention_until > datetime.now(_tz.utc):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail=(f"Document is under retention until "
                                    f"{document.retention_until.date().isoformat()} and cannot be deleted yet."))

    picked_up = bool(document.is_locked) or db.query(AgentRun.id).join(
        DocumentRevision, AgentRun.spec_revision_id == DocumentRevision.id
    ).filter(DocumentRevision.document_id == document.id).first() is not None
    user_shared = db.query(DocumentShare.id).filter(
        DocumentShare.document_id == document.id).first() is not None
    if picked_up or user_shared:
        reasons = []
        if picked_up:
            reasons.append("picked up by an agent")
        if user_shared:
            reasons.append("shared with specific users")
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(f"Document is {' and '.join(reasons)} and cannot be hard-deleted. "
                    "Deprecate it instead (soft delete)."),
        )

    db.query(DocumentRevision).filter(DocumentRevision.document_id == document.id).delete()
    db.delete(document)
    db.commit()


@router.get("/documents/{doc_id}/participants")
async def workspace_document_participants(
    slug: str, doc_id: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Participants + the caller's capability set for a WORKSPACE-scoped spec (participation model
    P1, atlas #568). Workspace managers govern/manage; grant is editor when the caller may edit, else
    viewer. Same response shape as the repo endpoint so the Participants panel is scope-agnostic."""
    from ..rbac import capabilities
    workspace, document = _ws_doc_or_403(slug, doc_id, db, current_user)
    _ws, _is_member, is_manager = _ws_access(slug, db, current_user)
    try:
        _ws_doc_or_403(slug, doc_id, db, current_user, need_edit=True)
        role = "editor"
    except HTTPException:
        role = "viewer"
    caps = sorted(capabilities.capabilities_from(
        role=role,
        is_human=not acts_as_agent(current_user),
        readiness=capabilities.readiness_str(document),
        locked=bool(getattr(document, "is_locked", False)),
        can_govern=is_manager,
        can_manage=is_manager,
    ))

    def _row(u, r, source):
        return {"user_id": str(u.id), "username": u.username,
                "type": getattr(u, "user_type", "human") or "human", "role": r, "source": source}

    participants, seen = [], set()
    author = db.query(User).filter(User.id == document.author_id).first() if document.author_id else None
    if author:
        participants.append(_row(author, "owner", "author"))
        seen.add(author.id)
    shares = db.query(DocumentShare).filter(
        DocumentShare.document_id == document.id, DocumentShare.user_id.isnot(None)).all()
    if shares:
        users = {u.id: u for u in db.query(User).filter(
            User.id.in_([s.user_id for s in shares])).all()}
        for s in shares:
            u = users.get(s.user_id)
            if u and u.id not in seen:
                participants.append(_row(u, s.role, "share"))
                seen.add(u.id)

    me = {"user_id": str(current_user.id), "username": current_user.username,
          "type": getattr(current_user, "user_type", "human") or "human",
          "role": role, "capabilities": caps}
    return {"me": me, "participants": participants}


class ImportConnectorItemBody(BaseModel):
    key: Optional[str] = None            # the item identifier (e.g. Jira PROJ-123, Linear ENG-42)
    action_name: Optional[str] = None    # override the auto-discovered read action
    input: Optional[dict] = None         # override the action input entirely
    title: Optional[str] = None


def _connector_item_to_doc(output, *, key: str = "", fallback_title=None, connector: str = ""):
    """Best-effort: turn a connector item payload into (title, markdown). Defensive — if the shape is
    unfamiliar we still dump the JSON so nothing is lost and the item is usable as context."""
    import json as _json
    item = output
    if isinstance(output, dict):
        for k in ("issue", "data", "result", "item", "node"):
            if isinstance(output.get(k), dict):
                item = output[k]
                break
    title, body_lines = fallback_title, []
    if isinstance(item, dict):
        fields = item.get("fields") if isinstance(item.get("fields"), dict) else {}
        title = (title or item.get("title") or item.get("summary") or fields.get("summary")
                 or item.get("name") or item.get("identifier") or item.get("key") or key or "Imported item")
        idf = item.get("key") or item.get("identifier") or key
        body_lines.append(f"**{idf}** — {title}" if idf else str(title))
        desc = item.get("description") or fields.get("description") or ""
        if isinstance(desc, (dict, list)):
            desc = _json.dumps(desc)[:4000]
        if desc:
            body_lines.append(str(desc))
        body_lines.append("```json\n" + _json.dumps(item, indent=2, default=str)[:8000] + "\n```")
    else:
        title = title or key or "Imported item"
        body_lines.append("```json\n" + _json.dumps(output, indent=2, default=str)[:8000] + "\n```")
    return (str(title)[:200] or "Imported item"), "\n\n".join(body_lines)


@router.post("/connections/{connection_id}/import-item")
async def import_connector_item(
    slug: str, connection_id: str, body: ImportConnectorItemBody,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Fetch ONE item from a connected connector (Jira/Linear) and materialize it as a workspace doc,
    so it can be attached as chat context (atlas #580). READ-ONLY: runs a single get/find action; write
    actions stay on the owner-only /connections/{id}/run path. Member + human."""
    from ..models.connector_connection import ConnectorConnection
    from ..models.document import Document, DocumentRevision, ContextType
    from ..services import connector_engine

    workspace, is_member, is_manager = _ws_access(slug, db, current_user)
    if acts_as_agent(current_user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only a person can import a connector item here")
    if not (is_member or is_manager):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    conn = db.query(ConnectorConnection).filter(
        ConnectorConnection.id == connection_id,
        ConnectorConnection.workspace_id == workspace.id).first()
    if not conn:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Connection not found")

    engine = connector_engine.resolve_connector_engine(conn.engine)

    action_name = (body.action_name or "").strip()
    if not action_name:  # auto-discover a read action from the piece
        try:
            actions = engine.list_actions(db, workspace, conn) or []
        except Exception:  # noqa: BLE001
            actions = []
        def _is_get(n: str) -> bool:
            n = (n or "").lower()
            return any(v in n for v in ("get", "find", "fetch", "read")) and \
                any(v in n for v in ("issue", "item", "record", "task", "ticket",
                                     "file", "node", "frame", "design", "page", "document", "component"))
        picks = [a.get("name") for a in actions
                 if isinstance(a, dict) and _is_get(a.get("name") or a.get("displayName") or "")]
        if picks:
            action_name = picks[0]
        else:
            names = [a.get("name") or a.get("displayName") for a in actions if isinstance(a, dict)]
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=("No get-item action found on this connector — pass action_name explicitly. "
                        f"Available: {', '.join(n for n in names if n) or 'none'}"))

    key = (body.key or "").strip()
    ckey = f"{conn.connector_key or ''} {conn.piece_name or ''}".lower()
    if body.input is not None:
        action_input = body.input
    elif not key:
        action_input = {}
    elif "jira" in ckey:
        action_input = {"issueIdOrKey": key}
    elif "linear" in ckey:
        action_input = {"issueId": key}
    else:
        action_input = {"id": key}

    try:
        result = engine.run_action(db, workspace, conn, action_name, action_input)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY,
                            detail=f"Connector action failed: {str(e)[:200]}")
    if not result or not result.get("ok"):
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY,
                            detail=(result or {}).get("error") or "Connector returned no item")

    title, content = _connector_item_to_doc(
        result.get("output"), key=key, fallback_title=body.title, connector=conn.connector_key)

    doc = Document(
        workspace_id=workspace.id, repository_id=None, title=title,
        author_id=current_user.id,
        authored_by_type=(getattr(current_user, "user_type", "human") or "human"),
        context_type=ContextType.durable_knowledge,
    )
    db.add(doc); db.flush()
    rev = DocumentRevision(
        document_id=doc.id, revision_number=1, editor_id=current_user.id, title=title,
        content_json={}, content_html="", content_text=content,
        summary=f"Imported from {conn.display_name or conn.connector_key}")
    db.add(rev); db.flush()
    doc.current_revision_id = rev.id
    db.commit()
    return {"document_id": str(doc.id), "title": title}


# ── Workspace Folders (project-independent, docs decoupling #421/#423) ──────────


def _ws_folder_or_403(slug: str, folder_id: str, db: Session, current_user: User, *, need_edit: bool = False):
    """(workspace, folder) if the caller may read (or edit) this workspace folder. Manager →
    always; else FGA viewer/editor on the folder (when on) or workspace membership (FGA off)."""
    from ..rbac import fga
    workspace, is_member, is_manager = _ws_access(slug, db, current_user)
    folder = db.query(Folder).filter(
        Folder.id == folder_id, Folder.workspace_id == workspace.id).first()
    if not folder:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Folder not found")
    if is_manager:
        return workspace, folder
    if fga.enabled():
        rel = "editor" if need_edit else "viewer"
        if fga.check(fga.user_ref(current_user.username), rel, fga.folder(folder_id)):
            return workspace, folder
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    if is_member:
        return workspace, folder
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")


@router.get("/folders", response_model=list[FolderResponse])
async def list_workspace_folders(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List workspace-level folders the caller may see. Grant-based like documents: owner/admin
    see all; others see folders reachable via a grant (workspace doc-space grant / folder share /
    workspace-public). FGA off → workspace members see all."""
    from ..rbac import fga
    workspace, is_member, is_manager = _ws_access(slug, db, current_user)
    fq = db.query(Folder).filter(Folder.workspace_id == workspace.id)
    folders = fq.order_by(Folder.path).all()
    if fga.enabled():
        if not is_manager:
            visible = set(fga.list_objects(fga.user_ref(current_user.username), "viewer", "folder"))
            folders = [f for f in folders if str(f.id) in visible]
            if not is_member and not folders:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    elif not is_member:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    return [FolderResponse.model_validate(f) for f in folders]


@router.post("/folders", response_model=FolderResponse, status_code=status.HTTP_201_CREATED)
async def create_workspace_folder(
    slug: str,
    data: FolderCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a workspace-level folder, independent of any project. It gets workspace_id set +
    the FGA folder.workspace edge (and parent edge when nested); repository_id stays null."""
    from ..rbac import fga
    workspace, is_member, is_manager = _ws_access(slug, db, current_user)
    may_create = (
        is_member
        or (fga.enabled() and fga.check(fga.user_ref(current_user.username), "docs_editor", fga.ws(slug)))
    )
    if not may_create:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    parent = None
    if data.parent_id is not None:
        parent = db.query(Folder).filter(
            Folder.id == data.parent_id, Folder.workspace_id == workspace.id).first()
        if not parent:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                                detail="Parent folder not found in this workspace")

    existing = db.query(Folder).filter(
        Folder.workspace_id == workspace.id,
        Folder.parent_id == data.parent_id,
        Folder.name == data.name,
    ).first()
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="A folder with this name already exists in the same location")

    new_id = uuid.uuid4()  # id first so the path's leaf label can embed it (uniqueness)
    folder = Folder(
        id=new_id,
        workspace_id=workspace.id,
        repository_id=None,
        parent_id=data.parent_id,
        name=data.name,
        path=_ws_folder_path(db, workspace.id, data.parent_id, data.name, new_id),
    )
    db.add(folder)
    db.commit()
    db.refresh(folder)

    try:  # FGA: folder.workspace home edge (+ parent when nested). No-op while off.
        fga.set_folder_workspace(folder.id, workspace.slug, parent_id=data.parent_id)
    except Exception:
        pass
    return FolderResponse.model_validate(folder)


@router.get("/folders/{folder_id}", response_model=FolderResponse)
async def get_workspace_folder(
    slug: str, folder_id: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Read one workspace-level folder."""
    _workspace, folder = _ws_folder_or_403(slug, folder_id, db, current_user)
    return FolderResponse.model_validate(folder)


@router.get("/folders/{folder_id}/contents")
async def get_workspace_folder_contents(
    slug: str, folder_id: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Child folders + documents inside a workspace folder, access-filtered per the caller."""
    from ..rbac import fga
    workspace, folder = _ws_folder_or_403(slug, folder_id, db, current_user)
    _ws, is_member, is_manager = _ws_access(slug, db, current_user)

    child_folders = db.query(Folder).filter(Folder.parent_id == folder.id).order_by(Folder.name).all()
    documents = (
        db.query(Document)
        .filter(Document.folder_id == folder.id, Document.context_status == ContextStatus.active)
        .order_by(Document.updated_at.desc()).all()
    )
    if fga.enabled() and not is_manager:
        vf = set(fga.list_objects(fga.user_ref(current_user.username), "viewer", "folder"))
        vd = set(fga.list_objects(fga.user_ref(current_user.username), "viewer", "document"))
        child_folders = [f for f in child_folders if str(f.id) in vf]
        documents = [d for d in documents if str(d.id) in vd]

    files = (
        db.query(FileAsset)
        .filter(FileAsset.folder_id == folder.id, FileAsset.workspace_id == workspace.id)
        .order_by(FileAsset.name).all()
    )
    return {
        "folder": FolderResponse.model_validate(folder),
        "folders": [FolderResponse.model_validate(f) for f in child_folders],
        "documents": [DocumentResponse.model_validate(d) for d in documents],
        "files": [_serialize_ws_file(f) for f in files],
    }


# ── Workspace-scoped files (docs-decoupling) ─────────────────────────────────────────────────────
# Files can live directly under a workspace (FileAsset.workspace_id, repository_id NULL) in a
# workspace folder — mirroring the repo /folders/files flow so the workspace Documents page has
# upload/list/download parity with the old per-repo docs index. Authorized by workspace access.

def _serialize_ws_file(f: FileAsset) -> dict:
    return {
        "id": str(f.id),
        "name": f.name,
        "folderId": str(f.folder_id) if f.folder_id else None,
        "mimeType": f.name.rsplit(".", 1)[-1] if "." in f.name else "unknown",
        "uploadedBy": str(f.uploader_id),
        "createdAt": str(f.created_at),
    }


class DocSearchRequest(BaseModel):
    query: str
    limit: int = 20
    answer: bool = False   # also synthesize a grounded, cited answer from the top hits (RAG)
    history: Optional[list[dict]] = None   # prior [{role, content}] turns → resolve follow-ups (conversational)


@router.post("/documents/search")
async def workspace_document_search(
    slug: str, body: DocSearchRequest,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Workspace-wide semantic search over spec content (atlas) — embed the query, rerank, and return the
    nearest chunks across EVERY spec, so you can find a term / scenario / any content without knowing the
    spec. With ``answer: true`` it also synthesizes a grounded, cited answer from the top hits (RAG).
    ``{results: [{document_id, doc_title, heading, snippet, score}], count, answer?}``."""
    workspace = get_workspace_or_404(slug, db, current_user)
    from ..services import doc_search
    if body.answer:
        out = doc_search.answer(db, workspace, body.query, history=body.history)
        return {"answer": out.get("answer"), "results": out.get("results", []),
                "count": len(out.get("results", []))}
    results = doc_search.search(db, workspace, body.query, limit=max(1, min(body.limit, 50)))
    return {"results": results, "count": len(results)}


@router.get("/files")
async def list_workspace_files(
    slug: str,
    folder_id: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Workspace-scoped file assets (optionally within a folder)."""
    ws = get_workspace_or_404(slug, db, current_user)
    q = db.query(FileAsset).filter(FileAsset.workspace_id == ws.id)
    if folder_id:
        q = q.filter(FileAsset.folder_id == folder_id)
    return [_serialize_ws_file(f) for f in q.order_by(FileAsset.name).all()]


@router.post("/files", status_code=status.HTTP_201_CREATED)
async def upload_workspace_file(
    slug: str,
    file: UploadFile = File(...),
    folder_id: Optional[str] = Form(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Upload a workspace-scoped file — a FileAsset with workspace_id set (repository_id NULL) plus a
    first FileVersion, bytes in the shared object store. Same-name upload appends a version."""
    ws = get_workspace_or_404(slug, db, current_user)
    if folder_id:
        folder = db.query(Folder).filter(
            Folder.id == folder_id, Folder.workspace_id == ws.id,
        ).first()
        if not folder:
            raise HTTPException(status_code=404, detail="Folder not found in this workspace")

    contents = await file.read()
    checksum = hashlib.sha256(contents).hexdigest()
    mime_type = file.content_type or "application/octet-stream"
    name = file.filename or "untitled"
    storage_key = make_key(f"files/ws/{ws.id}/{uuid.uuid4()}", name)
    blob_store.put_bytes(storage_key, contents, mime_type)

    existing = db.query(FileAsset).filter(
        FileAsset.workspace_id == ws.id,
        FileAsset.name == name,
        (FileAsset.folder_id == folder_id) if folder_id else FileAsset.folder_id.is_(None),
    ).first()
    if existing is not None:
        asset = existing
    else:
        asset = FileAsset(
            workspace_id=ws.id, repository_id=None,
            folder_id=folder_id if folder_id else None,
            name=name, uploader_id=current_user.id,
        )
        db.add(asset)
        db.flush()

    next_version = (db.query(func.max(FileVersion.version_number))
                    .filter(FileVersion.file_asset_id == asset.id).scalar() or 0) + 1
    version = FileVersion(
        file_asset_id=asset.id, version_number=next_version, storage_key=storage_key,
        mime_type=mime_type, size_bytes=len(contents), checksum=checksum,
        uploader_id=current_user.id,
    )
    db.add(version)
    db.flush()
    asset.current_version_id = version.id
    db.commit()
    db.refresh(asset)

    await event_bus.emit("file_uploaded", {
        "file": {
            "id": str(asset.id), "name": asset.name, "mime_type": mime_type,
            "size_bytes": len(contents),
            "folder": {"id": str(asset.folder_id)} if asset.folder_id else None,
        },
        "actor": {"id": str(current_user.id), "username": current_user.username},
        "workspace": {"id": str(ws.id), "slug": ws.slug},
    })
    return _serialize_ws_file(asset)


@router.get("/files/{file_id}/download")
async def download_workspace_file(
    slug: str,
    file_id: str,
    inline: bool = False,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Stream a workspace file's current version (``inline=true`` streams through the API for the
    same-origin in-app viewer; otherwise a presigned redirect when the store supports it)."""
    ws = get_workspace_or_404(slug, db, current_user)
    asset = db.query(FileAsset).filter(
        FileAsset.id == file_id, FileAsset.workspace_id == ws.id,
    ).first()
    if not asset:
        raise HTTPException(status_code=404, detail="File not found")

    version = None
    if asset.current_version_id:
        version = db.query(FileVersion).filter(FileVersion.id == asset.current_version_id).first()
    if version is None:
        version = (db.query(FileVersion).filter(FileVersion.file_asset_id == asset.id)
                   .order_by(FileVersion.version_number.desc()).first())
    if version is None:
        raise HTTPException(status_code=404, detail="File content not found")

    if os.path.isabs(version.storage_key) and os.path.exists(version.storage_key):
        return FileResponse(
            path=version.storage_key, media_type=version.mime_type, filename=asset.name,
            content_disposition_type="inline" if inline else "attachment",
        )
    presigned = None
    if not inline:
        try:
            presigned = blob_store.presign_get(version.storage_key, download_name=asset.name)
        except Exception:
            presigned = None
    if presigned:
        return RedirectResponse(presigned)
    try:
        data = blob_store.get_bytes(version.storage_key)
    except Exception:
        raise HTTPException(status_code=404, detail="File content not found")
    return StreamingResponse(
        io.BytesIO(data), media_type=version.mime_type,
        headers={"Content-Disposition": f'inline; filename="{asset.name}"'},
    )


class WorkspaceFileUpdate(BaseModel):
    """Rename and/or move a workspace file. Both fields optional; ``folder_id=None`` moves to root."""
    name: Optional[str] = None
    folder_id: Optional[str] = None


def _ws_file_or_404(slug: str, file_id: str, db: Session, current_user: User, *, need_edit: bool = False):
    """(workspace, asset) for a workspace-scoped file the caller may read (or edit). Edit follows the
    same rule as the folder that holds it: manager always; else FGA editor on the folder, or plain
    workspace membership when FGA is off / the file sits at the root."""
    from ..rbac import fga
    workspace, is_member, is_manager = _ws_access(slug, db, current_user)
    asset = db.query(FileAsset).filter(
        FileAsset.id == file_id, FileAsset.workspace_id == workspace.id,
    ).first()
    if not asset:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found")
    if is_manager:
        return workspace, asset
    if fga.enabled() and asset.folder_id:
        rel = "editor" if need_edit else "viewer"
        if fga.check(fga.user_ref(current_user.username), rel, fga.folder(str(asset.folder_id))):
            return workspace, asset
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    if is_member:
        return workspace, asset
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")


@router.patch("/files/{file_id}")
async def update_workspace_file(
    slug: str, file_id: str, data: WorkspaceFileUpdate,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Rename and/or move a workspace file asset (the tree's file "…" menu). Bytes are untouched —
    only the asset's label and its folder placement change."""
    workspace, asset = _ws_file_or_404(slug, file_id, db, current_user, need_edit=True)
    fields = data.model_dump(exclude_unset=True)

    new_name = (fields.get("name") or asset.name).strip() if "name" in fields else asset.name
    if not new_name:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Name cannot be empty")
    new_folder_id = fields.get("folder_id") if "folder_id" in fields else asset.folder_id

    if "folder_id" in fields and new_folder_id is not None:
        dest = db.query(Folder).filter(
            Folder.id == new_folder_id, Folder.workspace_id == workspace.id).first()
        if not dest:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                                detail="Destination folder not found in this workspace")

    clash = db.query(FileAsset).filter(
        FileAsset.workspace_id == workspace.id,
        FileAsset.name == new_name,
        FileAsset.id != asset.id,
        (FileAsset.folder_id == new_folder_id) if new_folder_id else FileAsset.folder_id.is_(None),
    ).first()
    if clash:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="A file with this name already exists in that folder")

    asset.name = new_name
    asset.folder_id = new_folder_id
    db.commit()
    db.refresh(asset)
    return _serialize_ws_file(asset)


@router.delete("/files/{file_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_workspace_file(
    slug: str, file_id: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Delete a workspace file asset and all its versions (blobs best-effort removed) — the workspace
    twin of the repo-scoped ``DELETE /repos/{owner}/{repo}/folders/files/{id}``."""
    _workspace, asset = _ws_file_or_404(slug, file_id, db, current_user, need_edit=True)
    versions = db.query(FileVersion).filter(FileVersion.file_asset_id == asset.id).all()
    for v in versions:
        if not v.storage_key:
            continue
        try:
            if os.path.isabs(v.storage_key) and os.path.exists(v.storage_key):
                os.remove(v.storage_key)           # legacy local blob
            else:
                blob_store.delete(v.storage_key)   # object-store (S3) blob
        except Exception:
            pass  # best-effort blob cleanup; the DB rows are the source of truth
    # Drop the asset's pointer first so the version rows can go, then delete them.
    asset.current_version_id = None
    db.flush()
    for v in versions:
        db.delete(v)
    db.delete(asset)
    db.commit()


@router.patch("/folders/{folder_id}", response_model=FolderResponse)
async def update_workspace_folder(
    slug: str, folder_id: str, data: FolderUpdate,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Rename and/or reparent a workspace folder (edit access required). Reparenting rebases the whole
    subtree (LTREE) with cycle + duplicate-name guards and re-points the FGA placement edge."""
    from .folders import move_folder_subtree
    workspace, folder = _ws_folder_or_403(slug, folder_id, db, current_user, need_edit=True)
    fields = data.model_dump(exclude_unset=True)

    reparenting = "parent_id" in fields
    new_parent_id = fields.get("parent_id") if reparenting else folder.parent_id
    new_name = fields.get("name") or folder.name
    old_path = str(folder.path)

    if reparenting and new_parent_id is not None:
        if str(new_parent_id) == str(folder.id):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                detail="A folder can't be moved into itself")
        new_parent = db.query(Folder).filter(
            Folder.id == new_parent_id, Folder.workspace_id == workspace.id).first()
        if not new_parent:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                                detail="Destination folder not found in this workspace")
        parent_path = str(new_parent.path)
        if parent_path == old_path or parent_path.startswith(old_path + "."):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                detail="A folder can't be moved into one of its own subfolders")

    clash = db.query(Folder).filter(
        Folder.workspace_id == workspace.id,
        Folder.parent_id == new_parent_id,
        Folder.name == new_name,
        Folder.id != folder.id,
    ).first()
    if clash:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="A folder with this name already exists in the same location")

    new_path = _ws_folder_path(db, workspace.id, new_parent_id, new_name, folder.id)
    folder.name = new_name
    folder.parent_id = new_parent_id
    db.flush()  # persist name/parent_id before the raw subtree path rebase
    move_folder_subtree(db, old_path, new_path, workspace_id=workspace.id)  # subtree, tenant-scoped

    if reparenting:
        try:  # FGA: re-point folder#parent so access follows the new location. No-op while off.
            from ..rbac import fga
            fga.set_folder_workspace(folder.id, workspace.slug, parent_id=new_parent_id)
        except Exception:
            pass

    db.commit()
    db.refresh(folder)
    return FolderResponse.model_validate(folder)


@router.post("/folders/{folder_id}/merge", response_model=FolderResponse)
async def merge_workspace_folder(
    slug: str, folder_id: str, into: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Merge this workspace folder INTO ``into`` (both in this workspace): its subfolders/documents/
    files move under the target (folders auto-renamed on name collision), then the source is deleted."""
    from .folders import merge_folder
    workspace, source = _ws_folder_or_403(slug, folder_id, db, current_user, need_edit=True)
    _ws2, target = _ws_folder_or_403(slug, into, db, current_user, need_edit=True)
    if str(source.id) == str(target.id):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="A folder can't be merged into itself")
    tpath, spath = str(target.path), str(source.path)
    if tpath == spath or tpath.startswith(spath + "."):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="A folder can't be merged into one of its own subfolders")
    merge_folder(db, source, target, workspace_id=workspace.id, workspace_slug=workspace.slug)
    db.refresh(target)
    return FolderResponse.model_validate(target)


@router.delete("/folders/{folder_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_workspace_folder(
    slug: str, folder_id: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Delete an empty workspace folder (no sub-folders or documents)."""
    _workspace, folder = _ws_folder_or_403(slug, folder_id, db, current_user, need_edit=True)
    if db.query(Folder).filter(Folder.parent_id == folder.id).count() > 0:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="Cannot delete folder: it contains sub-folders")
    if db.query(Document).filter(Document.folder_id == folder.id).count() > 0:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="Cannot delete folder: it contains documents")
    db.delete(folder)
    db.commit()


# ── Workspace doc-space grants (docs_viewer / docs_editor across ALL docs) ──────
# A workspace-level grant gives a user/team view or edit across every doc & folder in the
# workspace (Confluence-style space permission). FGA-only (no DB table) — manager-managed.


class WorkspaceDocGrantRequest(BaseModel):
    username: Optional[str] = None
    team_id: Optional[str] = None
    role: str = "viewer"  # viewer | editor


def _doc_grant_rows(db: Session, slug: str) -> list:
    """Display rows for the explicit workspace doc-space grants (users + teams)."""
    from ..rbac import fga
    from ..models.team import Team
    rows = []
    for g in fga.list_workspace_doc_grants(slug):
        u = g["user"]
        if u.startswith("group:") and u.endswith("#member"):
            tid = u[len("group:"):-len("#member")]
            team = db.query(Team).filter(Team.id == tid).first()
            rows.append({"kind": "team", "id": f"team:{tid}",
                         "name": f"Team: {team.name}" if team else f"Team {tid}", "role": g["role"]})
        elif u.startswith("user:") and u != "user:*":
            uname = u[len("user:"):]
            rows.append({"kind": "user", "id": uname, "username": uname, "name": uname, "role": g["role"]})
    return rows


@router.get("/doc-grants")
async def list_workspace_doc_grants(
    slug: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """List the explicit workspace doc-space grants (owner/admin only)."""
    _workspace, _is_member, is_manager = _ws_access(slug, db, current_user)
    if not is_manager:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only the workspace owner or an admin can view doc-space grants")
    return _doc_grant_rows(db, slug)


@router.post("/doc-grants", status_code=status.HTTP_201_CREATED)
async def add_workspace_doc_grant(
    slug: str, data: WorkspaceDocGrantRequest,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Grant a user or team view/edit across ALL docs in the workspace (owner/admin only).
    FGA-only — requires the service enabled. Idempotent; a role change replaces the prior one."""
    from ..rbac import fga
    from ..models.team import Team
    workspace, _is_member, is_manager = _ws_access(slug, db, current_user)
    if not is_manager:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only the workspace owner or an admin can manage doc-space grants")
    if data.role not in ("viewer", "editor"):
        raise HTTPException(status_code=422, detail="role must be 'viewer' or 'editor'")
    if not fga.enabled():
        raise HTTPException(status_code=400, detail="Workspace doc-space grants require FGA enabled")

    relation = "docs_editor" if data.role == "editor" else "docs_viewer"
    other = "docs_viewer" if relation == "docs_editor" else "docs_editor"

    if data.team_id:
        team = db.query(Team).filter(
            Team.id == data.team_id, Team.workspace_id == workspace.id).first()
        if not team:
            raise HTTPException(status_code=404, detail="Team not found in this workspace")
        try:
            fga.revoke_workspace_docs(slug, other, team_id=str(team.id))
            fga.grant_workspace_docs(slug, relation, team_id=str(team.id))
        except Exception:
            raise HTTPException(status_code=502, detail="Failed to write the grant")
        row = {"kind": "team", "id": f"team:{team.id}", "name": f"Team: {team.name}", "role": data.role}
    else:
        ident = (data.username or "").strip()
        if not ident:
            raise HTTPException(status_code=422, detail="username or team_id is required")
        if "@" in ident:
            target = db.query(User).filter(func.lower(User.email) == ident.lower()).first()
        else:
            target = db.query(User).filter(User.username == ident).first()
        if not target:
            raise HTTPException(status_code=404, detail="Target user not found")
        try:
            fga.revoke_workspace_docs(slug, other, username=target.username)
            fga.grant_workspace_docs(slug, relation, username=target.username)
        except Exception:
            raise HTTPException(status_code=502, detail="Failed to write the grant")
        row = {"kind": "user", "id": target.username, "username": target.username,
               "name": target.username, "role": data.role}
    return row


@router.delete("/doc-grants/{grantee}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_workspace_doc_grant(
    slug: str, grantee: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Revoke a workspace doc-space grant. ``grantee`` is a username or ``team:<id>``."""
    from ..rbac import fga
    _workspace, _is_member, is_manager = _ws_access(slug, db, current_user)
    if not is_manager:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only the workspace owner or an admin can manage doc-space grants")
    if not fga.enabled():
        raise HTTPException(status_code=400, detail="Workspace doc-space grants require FGA enabled")
    try:
        if grantee.startswith("team:"):
            tid = grantee[len("team:"):]
            for rel in ("docs_viewer", "docs_editor"):
                fga.revoke_workspace_docs(slug, rel, team_id=tid)
        else:
            for rel in ("docs_viewer", "docs_editor"):
                fga.revoke_workspace_docs(slug, rel, username=grantee)
    except Exception:
        raise HTTPException(status_code=502, detail="Failed to revoke the grant")
    return


# ── Per-document & per-folder sharing at the workspace scope (atlas #437) ───────
# The workspace mirror of the repo doc/folder share endpoints (#259/#402): grant a person, a
# team, or everyone-in-the-workspace viewer/editor access to a single doc or folder that lives
# in the Documents hub. Team/public grants are FGA-only. Docs: managed by owner/admin OR the
# doc's author; folders: owner/admin (no author). A folder share cascades to its docs.


class WorkspaceShareRequest(BaseModel):
    username: Optional[str] = None
    team_id: Optional[str] = None
    public: bool = False
    role: str = "viewer"  # viewer | editor


def _ws_resolve_user(db: Session, ident: Optional[str]):
    ident = (ident or "").strip()
    if not ident:
        return None
    if "@" in ident:
        return db.query(User).filter(func.lower(User.email) == ident.lower()).first()
    return db.query(User).filter(User.username == ident).first()


def _ws_db_share_row(db: Session, share: DocumentShare) -> dict:
    grantee = db.query(User).filter(User.id == share.user_id).first()
    return {"id": str(share.id), "user_id": str(share.user_id),
            "username": grantee.username if grantee else None, "role": share.role,
            "created_at": str(share.created_at), "kind": "user"}


def _ws_fga_extra_share_rows(db: Session, object_ref: str) -> list:
    """Team + workspace-public grants on a doc/folder — FGA-only (no DB row). Empty when off."""
    from ..rbac import fga
    from ..models.team import Team

    rows = []
    for g in fga.list_object_grants(object_ref):
        u = g["user"]
        if g["role"] == "workspace" or u == "user:*":
            rows.append({"id": "public", "user_id": "public", "username": "Anyone in the workspace",
                         "role": "viewer", "created_at": None, "kind": "public"})
        elif u.startswith("group:") and u.endswith("#member"):
            tid = u[len("group:"):-len("#member")]
            team = db.query(Team).filter(Team.id == tid).first()
            rows.append({"id": f"team:{tid}", "user_id": f"team:{tid}",
                         "username": f"Team: {team.name}" if team else f"Team {tid}",
                         "role": g["role"], "created_at": None, "kind": "team"})
    return rows


def _ws_doc_for_share(slug: str, doc_id: str, db: Session, current_user: User):
    """(workspace, document) if the caller may MANAGE this doc's sharing — owner/admin or the
    doc author. 404 if the doc isn't in this workspace, 403 otherwise."""
    workspace, _is_member, is_manager = _ws_access(slug, db, current_user)
    document = db.query(Document).filter(
        Document.id == doc_id, Document.workspace_id == workspace.id).first()
    if not document:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    if not (is_manager or document.author_id == current_user.id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only the workspace owner/admin or the document author can manage sharing")
    return workspace, document


def _ws_folder_for_share(slug: str, folder_id: str, db: Session, current_user: User):
    """(workspace, folder) if the caller may MANAGE this folder's sharing — owner/admin only."""
    workspace, _is_member, is_manager = _ws_access(slug, db, current_user)
    folder = db.query(Folder).filter(
        Folder.id == folder_id, Folder.workspace_id == workspace.id).first()
    if not folder:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Folder not found")
    if not is_manager:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only the workspace owner or an admin can manage folder sharing")
    return workspace, folder


def _ws_add_share(kind: str, obj_id: str, slug: str, data: WorkspaceShareRequest,
                  db: Session, current_user: User, *, author_id=None) -> dict:
    """Shared write path for a doc ('document') or folder ('folder') share. Person → DB row +
    FGA mirror; team/public → FGA-only. Idempotent per (object, user)."""
    from ..rbac import fga
    from ..models.team import Team

    if data.role not in SHARE_ROLES:
        raise HTTPException(status_code=422, detail=f"role must be one of {SHARE_ROLES}")
    is_folder = kind == "folder"
    obj_ref = fga.folder(obj_id) if is_folder else fga.doc(obj_id)
    share_fn = fga.share_folder if is_folder else fga.share_document
    unshare_fn = fga.unshare_folder if is_folder else fga.unshare_document
    share_ws = fga.share_folder_workspace if is_folder else fga.share_document_workspace
    col = DocumentShare.folder_id if is_folder else DocumentShare.document_id

    if data.public or data.team_id:
        if not fga.enabled():
            raise HTTPException(status_code=400,
                                detail="Public and team sharing require the authorization service (FGA) enabled")
        if data.public:
            if data.role != "viewer":
                raise HTTPException(status_code=422, detail="Public sharing is viewer-only")
            try:
                share_ws(obj_id, slug)
            except Exception:
                raise HTTPException(status_code=502, detail="Failed to write the share")
            return {"id": "public", "user_id": "public", "username": "Anyone in the workspace",
                    "role": "viewer", "created_at": None, "kind": "public"}
        team = db.query(Team).filter(Team.id == data.team_id).first()
        # team must belong to this workspace
        workspace = db.query(Workspace).filter(Workspace.slug == slug).first()
        if not team or (workspace and team.workspace_id != workspace.id):
            raise HTTPException(status_code=404, detail="Team not found in this workspace")
        try:
            unshare_fn(obj_id, "editor" if data.role == "viewer" else "viewer", group=str(team.id))
            share_fn(obj_id, data.role, group=str(team.id))
        except Exception:
            raise HTTPException(status_code=502, detail="Failed to write the share")
        return {"id": f"team:{team.id}", "user_id": f"team:{team.id}", "username": f"Team: {team.name}",
                "role": data.role, "created_at": None, "kind": "team"}

    target = _ws_resolve_user(db, data.username)
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target user not found")
    if author_id is not None and target.id == author_id:
        raise HTTPException(status_code=422, detail="The author already has full access")
    existing = db.query(DocumentShare).filter(col == obj_id, DocumentShare.user_id == target.id).first()
    old_role = existing.role if existing else None
    if existing:
        existing.role = data.role
        share = existing
    else:
        kw = {"folder_id": obj_id} if is_folder else {"document_id": obj_id}
        share = DocumentShare(user_id=target.id, role=data.role, granted_by=current_user.id, **kw)
        db.add(share)
    db.commit()
    db.refresh(share)
    try:
        if old_role and old_role != data.role:
            unshare_fn(obj_id, old_role, username=target.username, mirror=True)
        share_fn(obj_id, data.role, username=target.username, mirror=True)
    except Exception:
        pass
    return _ws_db_share_row(db, share)


def _ws_remove_share(kind: str, obj_id: str, slug: str, grantee: str, db: Session) -> None:
    from ..rbac import fga
    is_folder = kind == "folder"
    unshare_fn = fga.unshare_folder if is_folder else fga.unshare_document
    unshare_ws = fga.unshare_folder_workspace if is_folder else fga.unshare_document_workspace
    col = DocumentShare.folder_id if is_folder else DocumentShare.document_id

    if grantee == "public":
        try:
            unshare_ws(obj_id, slug)
        except Exception:
            pass
        return
    if grantee.startswith("team:"):
        tid = grantee[len("team:"):]
        for r in ("viewer", "editor"):
            try:
                unshare_fn(obj_id, r, group=tid)
            except Exception:
                pass
        return
    row = db.query(DocumentShare).filter(col == obj_id, DocumentShare.user_id == grantee).first()
    revoked = row.role if row else None
    db.query(DocumentShare).filter(col == obj_id, DocumentShare.user_id == grantee).delete()
    db.commit()
    if revoked:
        try:
            u = db.query(User).filter(User.id == grantee).first()
            if u:
                unshare_fn(obj_id, revoked, username=u.username, mirror=True)
        except Exception:
            pass


# ── Reviews & comments for repo-less workspace specs (atlas: specs are repo-independent) ──────────
# Workspace-scoped twins of the repo document review/comment routes (documents.py). Reviews and
# comments are keyed purely by ``document_id`` in the data model, so these reuse the same
# models/serialisation; auth is workspace doc access via ``_ws_doc_or_403`` (viewer = may see the
# doc = may comment/react, matching the repo routes). @mentions sync through the workspace-scoped
# service below; files on a comment belong to the workspace (``attachments.workspace_id``).


class DocumentReactionBody(BaseModel):
    emoji: str = Field(..., min_length=1, max_length=16)


@router.post("/documents/{doc_id}/reviews", response_model=DocumentReviewResponse)
async def submit_workspace_review(
    slug: str, doc_id: str, data: DocumentReviewCreate,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Submit (or update the caller's pending) review for a workspace spec. Mirrors the repo
    ``POST /documents/{doc_id}/reviews`` and rolls the doc's ``review_status`` the same way."""
    _workspace, document = _ws_doc_or_403(slug, doc_id, db, current_user)
    existing_review = db.query(DocumentReview).filter(
        DocumentReview.document_id == document.id,
        DocumentReview.reviewer_id == current_user.id,
        DocumentReview.status == "pending",
    ).first()
    if existing_review:
        existing_review.status = data.status
        existing_review.body = data.body
        if data.revision_number is not None:
            existing_review.revision_number = data.revision_number
        review = existing_review
    else:
        review = DocumentReview(
            document_id=document.id, issue_id=data.issue_id, reviewer_id=current_user.id,
            status=data.status, body=data.body, revision_number=data.revision_number,
        )
        db.add(review)
    if data.status == "approved":
        pending = db.query(DocumentReview).filter(
            DocumentReview.document_id == document.id,
            DocumentReview.status == "pending",
        ).count()
        document.review_status = "approved" if pending == 0 else "partially_approved"
    elif data.status == "changes_requested":
        document.review_status = "changes_requested"
    db.commit()
    db.refresh(review)
    return DocumentReviewResponse(
        id=review.id, document_id=review.document_id, issue_id=review.issue_id,
        reviewer_id=review.reviewer_id, reviewer_username=current_user.username,
        status=str(review.status.value) if hasattr(review.status, "value") else str(review.status),
        body=review.body, revision_number=review.revision_number,
        created_at=review.created_at, updated_at=review.updated_at, comments=[],
    )


@router.get("/documents/{doc_id}/reviews")
async def list_workspace_reviews(
    slug: str, doc_id: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """List all reviews for a workspace spec (with their linked comments)."""
    _workspace, document = _ws_doc_or_403(slug, doc_id, db, current_user)
    reviews = db.query(DocumentReview).filter(
        DocumentReview.document_id == document.id,
    ).order_by(DocumentReview.created_at.desc()).all()
    return [
        {
            "id": str(r.id),
            "document_id": str(r.document_id),
            "issue_id": str(r.issue_id) if r.issue_id else None,
            "reviewer_id": str(r.reviewer_id),
            "reviewer_username": r.reviewer.username,
            "status": str(r.status.value) if hasattr(r.status, "value") else str(r.status),
            "body": r.body,
            "revision_number": r.revision_number,
            "created_at": str(r.created_at),
            "updated_at": str(r.updated_at),
            "comments": [
                {
                    "id": str(c.id),
                    "body": c.body,
                    "section_ref": c.section_ref,
                    "author_username": c.author.username,
                    "resolved": c.resolved,
                    "resolved_by_username": c.resolver.username if c.resolver else None,
                    "resolved_at": str(c.resolved_at) if c.resolved_at else None,
                    "created_at": str(c.created_at),
                }
                for c in r.comments
            ],
        }
        for r in reviews
    ]


class WsRequestReviewInput(BaseModel):
    reviewer_usernames: list[str] = Field(default_factory=list)
    message: Optional[str] = None


@router.post("/documents/{doc_id}/request-review")
async def request_workspace_review(
    slug: str, doc_id: str, data: WsRequestReviewInput,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Request review on a workspace spec from specific people. Mirrors the repo
    ``POST /documents/{doc_id}/request-review`` and opens a pending review per reviewer.

    If no reviewers are named, the author (the requester) becomes the sole approver: a pending
    review is opened for them so the doc still moves into review and they can approve it themselves.
    """
    _workspace, document = _ws_doc_or_403(slug, doc_id, db, current_user)

    current_revision_number = None
    if document.current_revision_id:
        revision = db.query(DocumentRevision).filter(
            DocumentRevision.id == document.current_revision_id,
        ).first()
        if revision:
            current_revision_number = revision.revision_number

    document.review_status = "pending_review"

    def _open_pending(reviewer_id):
        # Don't double-open a pending review for the same person.
        existing = db.query(DocumentReview).filter(
            DocumentReview.document_id == document.id,
            DocumentReview.reviewer_id == reviewer_id,
            DocumentReview.status == "pending",
        ).first()
        if existing:
            return None
        review = DocumentReview(
            document_id=document.id, reviewer_id=reviewer_id,
            requested_by_id=current_user.id, status="pending",
            revision_number=current_revision_number,
        )
        db.add(review)
        return review

    reviews = []
    for username in data.reviewer_usernames:
        user = db.query(User).filter(User.username == username).first()
        if user:
            opened = _open_pending(user.id)
            if opened is not None:
                reviews.append(opened)

    # No reviewers named → the author is the only approver.
    if not data.reviewer_usernames:
        opened = _open_pending(current_user.id)
        if opened is not None:
            reviews.append(opened)

    db.commit()

    reviewer_ids = [str(r.reviewer_id) for r in reviews]
    await event_bus.emit("review_requested", {
        "document": {"id": str(document.id), "title": document.title},
        "reviewer_ids": reviewer_ids,
        "actor": {"id": str(current_user.id), "username": current_user.username},
    })

    return {"status": "review_requested", "reviewers": len(reviews)}


@router.post("/documents/{doc_id}/comments")
async def add_workspace_document_comment(
    slug: str, doc_id: str, data: DocumentCommentCreate,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key),
):
    """Add a comment on a workspace spec (optionally tied to a review, section, or line span). Agents
    call this with their API key (ros MCP ``add_document_comment``)."""
    workspace, document = _ws_doc_or_403(slug, doc_id, db, current_user)
    if data.parent_comment_id is not None:
        parent = db.query(DocumentComment).filter(
            DocumentComment.id == data.parent_comment_id,
            DocumentComment.document_id == document.id,
        ).first()
        if not parent:
            raise HTTPException(status_code=404, detail="Parent comment not found on this document")
    from ..services import attachments as attachments_service
    comment = DocumentComment(
        document_id=document.id, review_id=data.review_id, author_id=current_user.id,
        body=data.body, section_ref=data.section_ref,
        line_start=data.line_start, line_end=data.line_end, anchor_text=data.anchor_text,
        revision_number=data.revision_number, parent_comment_id=data.parent_comment_id,
        pending=data.pending,
    )
    db.add(comment)
    db.flush()
    # Files the person attached (uploaded earlier through /attachments) are linked in the SAME
    # transaction as the comment, so a failure leaves neither behind and the composer keeps its draft.
    attachments_service.link_attachments(
        db, source_type="doc_comment", source_id=comment.id, attachment_ids=data.attachment_ids,
        workspace=workspace, uploader_id=current_user.id,
    )
    db.commit()
    db.refresh(comment)
    # @mentions in the comment → inbox + best-effort Slack (workspace-scoped, repo-independent).
    # A pending (unsubmitted review) comment notifies nobody until the review is submitted.
    from ..services import mentions
    if not comment.pending:
        mentions.sync_workspace_mentions_safe(
            db, source_type="doc_comment", source_id=comment.id,
            text=comment.body, author_id=current_user.id, workspace_id=workspace.id,
        )
    return {
        "id": str(comment.id),
        "body": comment.body,
        "section_ref": comment.section_ref,
        "line_start": comment.line_start,
        "line_end": comment.line_end,
        "anchor_text": comment.anchor_text,
        "author_username": current_user.username,
        "resolved": comment.resolved,
        "resolved_by_username": None,
        "resolved_at": None,
        "revision_number": comment.revision_number,
        "parent_comment_id": str(comment.parent_comment_id) if comment.parent_comment_id else None,
        "pending": comment.pending,
        "batch_id": None,
        "submitted_at": None,
        "reactions": {},
        "created_at": str(comment.created_at),
        "edited_at": None,
        "attachments": attachments_service.workspace_serialized_by_comment(
            db, [comment.id], slug, document.id).get(str(comment.id), []),
    }


@router.post("/documents/{doc_id}/comments/submit-review")
async def submit_workspace_document_comment_review(
    slug: str, doc_id: str, data: DocumentReviewBatchSubmit,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key),
):
    """Submit the caller's pending comments on this workspace spec as ONE review (batch review): they
    become visible to everyone, share a ``batch_id`` and notify their @mentions. An optional
    ``summary`` is posted as a document-level comment in the same batch. An agent fetches the batch
    with the ros MCP ``get_document_review`` tool. 400 if there is nothing pending and no summary."""
    from ..services.comment_threads import submit_review_batch
    from ..services import mentions
    workspace, document = _ws_doc_or_403(slug, doc_id, db, current_user)
    try:
        batch_id, comments = submit_review_batch(
            db, document, current_user, summary=data.summary, revision_number=data.revision_number)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    db.commit()
    for c in comments:
        mentions.sync_workspace_mentions_safe(
            db, source_type="doc_comment", source_id=c.id,
            text=c.body, author_id=current_user.id, workspace_id=workspace.id,
        )
    await event_bus.emit("document_review_submitted", {
        "document": {"id": str(document.id), "title": document.title},
        "review": {"batch_id": str(batch_id), "count": len(comments)},
        "actor": {"id": str(current_user.id), "username": current_user.username},
        "workspace": {"id": str(workspace.id), "slug": slug},
    })
    return {"batch_id": str(batch_id), "count": len(comments), "comment_ids": [str(c.id) for c in comments]}


@router.post("/documents/{doc_id}/attachments")
async def upload_workspace_document_attachment(
    slug: str, doc_id: str, file: UploadFile = File(...),
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Upload a file to attach to a comment on this document (paste, drop or pick in the comment box).
    The file starts unlinked and only its uploader can claim it; send the returned id as
    ``attachment_ids`` with the comment. Anyone who may comment on the document may upload."""
    from ..services import attachments as attachments_service
    workspace, document = _ws_doc_or_403(slug, doc_id, db, current_user)
    # One byte past the limit is enough to tell the service the file is too big, without reading all of it.
    data = await file.read(attachments_service.MAX_ATTACHMENT_BYTES + 1)
    att = attachments_service.create_attachment(
        db, workspace=workspace, uploader_id=current_user.id, filename=file.filename or "file",
        content_type=file.content_type, data=data,
    )
    return attachments_service.serialize_workspace(att, slug, document.id)


@router.get("/documents/{doc_id}/attachments/{attachment_id}/download")
async def download_workspace_document_attachment(
    slug: str, doc_id: str, attachment_id: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Download a file from a comment on this document. Same access as reading the document; a file that
    is not on one of its comments (or not the caller's own unsent upload) is a 404."""
    from ..models.attachment import Attachment
    workspace, document = _ws_doc_or_403(slug, doc_id, db, current_user)
    try:
        att = db.query(Attachment).filter(
            Attachment.id == attachment_id, Attachment.workspace_id == workspace.id).first()
    except Exception:  # a malformed id
        att = None
    on_this_doc = bool(att and att.source_type == "doc_comment" and att.source_id and db.query(
        DocumentComment.id).filter(DocumentComment.id == att.source_id,
                                   DocumentComment.document_id == document.id).first())
    my_unsent = bool(att and att.source_id is None and att.uploader_id == current_user.id)
    if not att or not att.blob_key or not (on_this_doc or my_unsent):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Attachment not found")
    ctype = att.content_type or "application/octet-stream"
    # Only plain pictures may open in the browser; anything else (html, svg, …) downloads, so an uploaded
    # page can never run on this origin.
    inline = ctype.lower().startswith("image/") and "svg" not in ctype.lower()
    safe_name = (att.filename or "file").replace('"', "").replace("\r", "").replace("\n", "")
    return StreamingResponse(
        io.BytesIO(blob_store.get_bytes(att.blob_key)), media_type=ctype,
        headers={"Content-Disposition": f'{"inline" if inline else "attachment"}; filename="{safe_name}"',
                 "X-Content-Type-Options": "nosniff"},
    )


@router.get("/documents/{doc_id}/comments")
async def list_workspace_document_comments(
    slug: str, doc_id: str, open_only: bool = False,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key),
):
    """List all comments on a workspace spec, with per-comment emoji reactions. ``open_only=true``
    keeps only the threads that block approval (services/comment_threads) plus their replies."""
    from .documents import _in_open_threads, _reactions_map
    from ..services.comment_threads import visible_to
    _workspace, document = _ws_doc_or_403(slug, doc_id, db, current_user)
    comments = visible_to(db.query(DocumentComment).filter(
        DocumentComment.document_id == document.id,
    ), current_user).order_by(DocumentComment.created_at).all()
    if open_only:
        from ..services.comment_threads import open_thread_ids
        comments = _in_open_threads(comments, open_thread_ids(db, document))
    reactions = _reactions_map(db, [c.id for c in comments], current_user.id)
    from ..services import attachments as attachments_service
    files = attachments_service.workspace_serialized_by_comment(db, [c.id for c in comments], slug, document.id)
    return [
        {
            "id": str(c.id),
            "document_id": str(c.document_id),
            "review_id": str(c.review_id) if c.review_id else None,
            "author_id": str(c.author_id),
            "body": c.body,
            "section_ref": c.section_ref,
            "line_start": c.line_start,
            "line_end": c.line_end,
            "anchor_text": c.anchor_text,
            "author_username": c.author.username,
            "resolved": c.resolved,
            "resolved_by_username": c.resolver.username if c.resolver else None,
            "resolved_at": str(c.resolved_at) if c.resolved_at else None,
            "revision_number": c.revision_number,
            "parent_comment_id": str(c.parent_comment_id) if c.parent_comment_id else None,
            "pending": bool(c.pending),
            "batch_id": str(c.batch_id) if c.batch_id else None,
            "submitted_at": c.submitted_at.isoformat() if c.submitted_at else None,
            "reactions": reactions.get(str(c.id), {}),
            "created_at": str(c.created_at),
            "edited_at": str(c.edited_at) if c.edited_at else None,
            "attachments": files.get(str(c.id), []),
        }
        for c in comments
    ]


def _own_comment_or_error(db, document, comment_id, current_user) -> DocumentComment:
    """The comment, if it is on this document and the caller wrote it. 404 if it isn't here, 403 if it
    is someone else's — only the author may rewrite or remove a comment."""
    comment = db.query(DocumentComment).filter(
        DocumentComment.id == comment_id, DocumentComment.document_id == document.id,
    ).first()
    if not comment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Comment not found")
    if comment.author_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You can only change your own comments")
    return comment


@router.patch("/documents/{doc_id}/comments/{comment_id}")
async def edit_workspace_document_comment(
    slug: str, doc_id: str, comment_id: str, data: DocumentCommentUpdate,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Author rewrites their own comment's text. Files stay as they were; @mentions are re-synced."""
    from datetime import datetime, timezone
    workspace, document = _ws_doc_or_403(slug, doc_id, db, current_user)
    comment = _own_comment_or_error(db, document, comment_id, current_user)
    body = data.body.strip()
    if not body:
        raise HTTPException(status_code=422, detail="Comment can't be empty")
    if body != comment.body:
        comment.body = body
        comment.edited_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(comment)
        if not comment.pending:   # a pending review comment's mentions sync when it's submitted
            from ..services import mentions
            mentions.sync_workspace_mentions_safe(
                db, source_type="doc_comment", source_id=comment.id,
                text=comment.body, author_id=current_user.id, workspace_id=workspace.id,
            )
    return {"id": str(comment.id), "body": comment.body,
            "edited_at": str(comment.edited_at) if comment.edited_at else None}


@router.delete("/documents/{doc_id}/comments/{comment_id}", status_code=204)
async def delete_workspace_document_comment(
    slug: str, doc_id: str, comment_id: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Author deletes their own comment, with its files, reactions and @mentions. Replies the author
    wrote themselves go with it; if someone else replied, the comment stays (409) so their words
    aren't removed by someone else's delete."""
    from ..models.attachment import Attachment
    from ..models.mention import Mention
    _workspace, document = _ws_doc_or_403(slug, doc_id, db, current_user)
    comment = _own_comment_or_error(db, document, comment_id, current_user)
    # The comment plus everything under it (replies nest to any depth).
    doomed, frontier = [comment], [comment.id]
    while frontier:
        kids = db.query(DocumentComment).filter(DocumentComment.parent_comment_id.in_(frontier)).all()
        doomed.extend(kids)
        frontier = [k.id for k in kids]
    if any(c.author_id != current_user.id for c in doomed):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Others have replied to this comment, so it can't be deleted. Edit it instead.",
        )
    ids = [c.id for c in doomed]
    files = db.query(Attachment).filter(
        Attachment.source_type == "doc_comment", Attachment.source_id.in_(ids)).all()
    keys = [a.blob_key for a in files if a.blob_key]
    for a in files:
        db.delete(a)
    db.query(Mention).filter(Mention.source_type == "doc_comment", Mention.source_id.in_(ids)).delete(
        synchronize_session=False)
    # One statement removes the whole subtree (reactions go with their comment via the FK cascade).
    db.query(DocumentComment).filter(DocumentComment.id.in_(ids)).delete(synchronize_session=False)
    db.commit()
    for key in keys:   # after the commit: a blob left behind is harmless, a row pointing at a missing blob is not
        try:
            blob_store.delete(key)
        except Exception:
            pass
    return Response(status_code=204)


@router.patch("/documents/{doc_id}/comments/{comment_id}/resolve")
async def resolve_workspace_comment(
    slug: str, doc_id: str, comment_id: str, resolved: Optional[bool] = None,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key),
):
    """Toggle resolved status of a workspace spec comment, or set it with ``?resolved=true|false``
    (safe to retry — the ros MCP ``resolve_document_comment`` tool always sets it)."""
    from ..services.comment_threads import apply_resolved
    _workspace, document = _ws_doc_or_403(slug, doc_id, db, current_user)
    comment = db.query(DocumentComment).filter(
        DocumentComment.id == comment_id, DocumentComment.document_id == document.id,
    ).first()
    if not comment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Comment not found")
    apply_resolved(comment, resolved, current_user)
    db.commit()
    db.refresh(comment)
    return {
        "resolved": comment.resolved,
        "resolved_by_username": comment.resolver.username if comment.resolver else None,
        "resolved_at": str(comment.resolved_at) if comment.resolved_at else None,
    }


@router.post("/documents/{doc_id}/comments/{comment_id}/reactions")
async def toggle_workspace_comment_reaction(
    slug: str, doc_id: str, comment_id: str, data: DocumentReactionBody,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Toggle an emoji reaction on a workspace spec comment (any doc reader may react)."""
    from .documents import _reactions_map
    _workspace, document = _ws_doc_or_403(slug, doc_id, db, current_user)
    comment = db.query(DocumentComment).filter(
        DocumentComment.id == comment_id, DocumentComment.document_id == document.id,
    ).first()
    if not comment:
        raise HTTPException(status_code=404, detail="Comment not found")
    existing = db.query(DocumentCommentReaction).filter(
        DocumentCommentReaction.comment_id == comment_id,
        DocumentCommentReaction.user_id == current_user.id,
        DocumentCommentReaction.emoji == data.emoji,
    ).first()
    if existing:
        db.delete(existing)
    else:
        db.add(DocumentCommentReaction(comment_id=comment.id, user_id=current_user.id, emoji=data.emoji))
    db.commit()
    return {"comment_id": comment_id, "reactions": _reactions_map(db, [comment.id], current_user.id).get(comment_id, {})}


@router.get("/mentions/suggest")
async def suggest_workspace_mentions(
    slug: str, q: str = "",
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """@-typeahead for a workspace-scoped compose box (repo-less spec comments). People only —
    cross-referencing issues/docs stays repo-scoped. Shape mirrors the repo /mentions/suggest
    ({users, items}) so the shared MentionTextarea can consume either."""
    get_workspace_or_404(slug, db, current_user)
    ql = (q or "").strip().lstrip("@#").strip().lower()
    unames = sorted({m["username"] for m in (get_workspace_members(slug) or []) if m.get("username")})
    if ql:
        unames = [u for u in unames if ql in u.lower()]
    rows = db.query(User).filter(User.username.in_(unames)).all() if unames else []
    users = [
        {"username": r.username, "avatar_url": getattr(r, "avatar_url", None),
         "user_type": getattr(r, "user_type", None)}
        for r in rows if getattr(r, "user_type", None) != "agent"   # agents don't read an inbox
    ]
    users.sort(key=lambda u: u["username"])
    users = users[:8]
    items = [
        {"type": "user", "label": u["username"], "sublabel": u.get("user_type") or "member",
         "insert": f"@{u['username']} ", "href": None}
        for u in users
    ]
    return {"users": users, "items": items}


# ── Track-changes suggestions for repo-less workspace specs (atlas #600, repo-independent) ────────
# Workspace-scoped twins of the repo document suggestion routes (documents.py). Accept splices the
# proposed text over the re-located anchor and commits a NEW revision — human-gated, like the repo
# route (accountability sits with humans). Suggestions have no repository, only a document.


@router.post("/documents/{doc_id}/suggestions")
async def create_workspace_suggestion(
    slug: str, doc_id: str, data: DocumentSuggestionCreate,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Propose a track-changes edit to an anchored span. Any collaborator with doc access may
    propose; it stays ``pending`` until a human editor accepts or rejects it."""
    from .documents import _suggestion_dict
    _workspace, document = _ws_doc_or_403(slug, doc_id, db, current_user)
    s = DocumentSuggestion(
        document_id=document.id, author_id=current_user.id, proposed_text=data.proposed_text,
        line_start=data.line_start, line_end=data.line_end, anchor_text=data.anchor_text,
        note=data.note, revision_number=data.revision_number,
    )
    db.add(s)
    db.commit()
    db.refresh(s)
    return _suggestion_dict(s)


@router.get("/documents/{doc_id}/suggestions")
async def list_workspace_suggestions(
    slug: str, doc_id: str, status_filter: Optional[str] = None,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """List a workspace spec's suggestions (newest first). ``status_filter`` = pending|accepted|rejected."""
    from .documents import _suggestion_dict
    _workspace, document = _ws_doc_or_403(slug, doc_id, db, current_user)
    qy = db.query(DocumentSuggestion).filter(DocumentSuggestion.document_id == document.id)
    if status_filter:
        qy = qy.filter(DocumentSuggestion.status == status_filter)
    return [_suggestion_dict(s) for s in qy.order_by(DocumentSuggestion.created_at.desc()).all()]


@router.post("/documents/{doc_id}/suggestions/{suggestion_id}/accept")
async def accept_workspace_suggestion(
    slug: str, doc_id: str, suggestion_id: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Accept a suggestion — splice ``proposed_text`` over its anchored span and commit a new revision.
    Human-gated. Refuses if the anchored text no longer appears (would corrupt the doc)."""
    from .documents import _locate_block, _suggestion_dict
    _workspace, document = _ws_doc_or_403(slug, doc_id, db, current_user, need_edit=True)
    if acts_as_agent(current_user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Accountability action: only a human can accept a suggestion")
    if getattr(document, "is_locked", False):
        raise HTTPException(status_code=423, detail="Document is locked — unlock it first to make changes.")

    s = db.query(DocumentSuggestion).filter(
        DocumentSuggestion.id == suggestion_id, DocumentSuggestion.document_id == document.id,
    ).first()
    if not s:
        raise HTTPException(status_code=404, detail="Suggestion not found")
    if s.status != "pending":
        raise HTTPException(status_code=409, detail=f"Suggestion already {s.status}")

    cur = db.query(DocumentRevision).filter(
        DocumentRevision.id == document.current_revision_id).first()
    base_md = (cur.content_text if cur else "") or ""
    lines = base_md.split("\n")
    at = _locate_block(s.anchor_text, lines)
    if at is None:
        raise HTTPException(
            status_code=409,
            detail="Suggestion is outdated — the original text no longer appears in the current revision.",
        )
    start, end = at
    new_lines = lines[:start] + (s.proposed_text.split("\n") if s.proposed_text != "" else []) + lines[end:]
    new_md = "\n".join(new_lines)

    max_rev = db.query(func.max(DocumentRevision.revision_number)).filter(
        DocumentRevision.document_id == document.id).scalar() or 0
    revision = DocumentRevision(
        document_id=document.id, revision_number=max_rev + 1, editor_id=current_user.id,
        title=document.title,
        content_json={"type": "doc", "format": "markdown", "source": new_md},
        content_html=new_md, content_text=new_md,
        summary=f"Accepted suggestion by {s.author.username if s.author else 'collaborator'}",
    )
    db.add(revision)
    db.flush()
    document.current_revision_id = revision.id
    s.status = "accepted"
    s.resolved_by_id = current_user.id
    s.resolved_at = func.now()
    s.applied_revision_number = revision.revision_number
    try:  # the spec content changed — rebuild retrieval chunks (best-effort)
        from ..services import chunking
        chunking.reindex_document(db, document)
    except Exception:  # pragma: no cover
        pass
    db.commit()
    db.refresh(s)
    db.refresh(revision)
    try:  # re-decompose / score / structure / embed the newly-live content (best-effort)
        from .documents import (_schedule_spec_extraction, _schedule_spec_scoring,
                                 _schedule_spec_structure, _schedule_doc_embedding)
        _schedule_spec_extraction(document.id)
        _schedule_spec_scoring(document.id)
        _schedule_spec_structure(document.id)
        _schedule_doc_embedding(document.id)
    except Exception:  # pragma: no cover
        pass
    return _suggestion_dict(s)


@router.post("/documents/{doc_id}/suggestions/{suggestion_id}/reject")
async def reject_workspace_suggestion(
    slug: str, doc_id: str, suggestion_id: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Reject a suggestion (no doc change). Human-gated, like request-changes on a spec."""
    from .documents import _suggestion_dict
    _workspace, document = _ws_doc_or_403(slug, doc_id, db, current_user, need_edit=True)
    if acts_as_agent(current_user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Accountability action: only a human can reject a suggestion")
    s = db.query(DocumentSuggestion).filter(
        DocumentSuggestion.id == suggestion_id, DocumentSuggestion.document_id == document.id,
    ).first()
    if not s:
        raise HTTPException(status_code=404, detail="Suggestion not found")
    if s.status != "pending":
        raise HTTPException(status_code=409, detail=f"Suggestion already {s.status}")
    s.status = "rejected"
    s.resolved_by_id = current_user.id
    s.resolved_at = func.now()
    db.commit()
    db.refresh(s)
    return _suggestion_dict(s)


@router.get("/documents/{doc_id}/shares")
async def list_ws_document_shares(
    slug: str, doc_id: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """List a workspace document's share grants (manager or author only)."""
    from ..rbac import fga
    _ws, _doc = _ws_doc_for_share(slug, doc_id, db, current_user)
    return [_ws_db_share_row(db, s) for s in
            db.query(DocumentShare).filter(DocumentShare.document_id == doc_id).all()] \
        + _ws_fga_extra_share_rows(db, fga.doc(doc_id))


@router.post("/documents/{doc_id}/shares", status_code=status.HTTP_201_CREATED)
async def add_ws_document_share(
    slug: str, doc_id: str, data: WorkspaceShareRequest,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Share a workspace document with a person, team, or the whole workspace (viewer|editor)."""
    workspace, document = _ws_doc_for_share(slug, doc_id, db, current_user)
    return _ws_add_share("document", doc_id, workspace.slug, data, db, current_user, author_id=document.author_id)


@router.delete("/documents/{doc_id}/shares/{grantee}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_ws_document_share(
    slug: str, doc_id: str, grantee: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Revoke a workspace document share (grantee = user_id, 'public', or 'team:<id>')."""
    workspace, _doc = _ws_doc_for_share(slug, doc_id, db, current_user)
    _ws_remove_share("document", doc_id, workspace.slug, grantee, db)


@router.get("/folders/{folder_id}/shares")
async def list_ws_folder_shares(
    slug: str, folder_id: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """List a workspace folder's share grants (its docs inherit them). Owner/admin only."""
    from ..rbac import fga
    _ws_folder_for_share(slug, folder_id, db, current_user)
    return [_ws_db_share_row(db, s) for s in
            db.query(DocumentShare).filter(DocumentShare.folder_id == folder_id).all()] \
        + _ws_fga_extra_share_rows(db, fga.folder(folder_id))


@router.post("/folders/{folder_id}/shares", status_code=status.HTTP_201_CREATED)
async def add_ws_folder_share(
    slug: str, folder_id: str, data: WorkspaceShareRequest,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Share a workspace folder (its docs inherit the grant recursively)."""
    workspace, _folder = _ws_folder_for_share(slug, folder_id, db, current_user)
    return _ws_add_share("folder", folder_id, workspace.slug, data, db, current_user)


@router.delete("/folders/{folder_id}/shares/{grantee}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_ws_folder_share(
    slug: str, folder_id: str, grantee: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Revoke a workspace folder share (grantee = user_id, 'public', or 'team:<id>')."""
    workspace, _folder = _ws_folder_for_share(slug, folder_id, db, current_user)
    _ws_remove_share("folder", folder_id, workspace.slug, grantee, db)


# ── Per-workspace LLM budget + spend key (atlas #490 P3 / #493) ─────────────────
# Owner/admin set a monthly USD budget; the workspace's LiteLLM Proxy virtual key enforces it
# (429 when exceeded) and meters spend. Provisioning the key is idempotent + best-effort.


class WorkspaceLlmBudgetUpdate(BaseModel):
    monthly_budget_usd: Optional[float] = None  # null = unlimited


def _llm_budget_state(workspace) -> dict:
    from ..services import llm_budget
    info = llm_budget.workspace_key_info(workspace)
    b = workspace.llm_monthly_budget_usd
    return {
        "monthly_budget_usd": float(b) if b is not None else None,
        "has_key": bool(workspace.llm_virtual_key_enc),
        "spend_usd": (info or {}).get("spend"),
        "proxy_enabled": llm_budget.admin_enabled(),
    }


@router.get("/llm-budget")
async def get_workspace_llm_budget(
    slug: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Owner/admin: this workspace's LLM monthly budget + current spend (from its proxy key)."""
    workspace, _is_member, is_manager = _ws_access(slug, db, current_user)
    if not is_manager:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only the workspace owner or an admin can view the LLM budget")
    return _llm_budget_state(workspace)


@router.put("/llm-budget")
async def set_workspace_llm_budget(
    slug: str, data: WorkspaceLlmBudgetUpdate,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Owner/admin: set (or clear, with null) the monthly USD budget; provisions the workspace's
    proxy virtual key + pushes the cap so the proxy enforces it."""
    from decimal import Decimal
    from ..services import llm_budget
    workspace, _is_member, is_manager = _ws_access(slug, db, current_user)
    if not is_manager:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only the workspace owner or an admin can set the LLM budget")
    if data.monthly_budget_usd is not None and data.monthly_budget_usd < 0:
        raise HTTPException(status_code=422, detail="Budget must be >= 0")
    budget = Decimal(str(data.monthly_budget_usd)) if data.monthly_budget_usd is not None else None
    llm_budget.set_workspace_budget(db, workspace, budget)
    db.refresh(workspace)
    return _llm_budget_state(workspace)
