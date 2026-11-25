"""Repository API routes."""

from typing import List
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from sqlalchemy import or_

from ..core.database import get_db
from ..core.access import ensure_repo_access, ensure_workspace_full_access, listable_repo_ids_for_user
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..models.user import User
from ..models.repository import Repository, RepositoryMember
from ..models.workspace import Workspace
from ..rbac.enforcer import get_workspace_members
from ..schemas.repository import (
    RepositoryCreate,
    RepositoryUpdate,
    RepositoryResponse,
    RepositoryListResponse
)

router = APIRouter()


@router.get("", response_model=RepositoryListResponse)
async def list_repositories(
    skip: int = 0,
    limit: int = 50,
    search: str = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """List repositories accessible to the current user."""
    query = db.query(Repository)

    # Filter by search term if provided
    if search:
        query = query.filter(
            or_(
                Repository.name.ilike(f"%{search}%"),
                Repository.description.ilike(f"%{search}%")
            )
        )

    # Role-aware visibility: repos the user owns + explicit grants + every repo in a workspace
    # where they own it or hold a full-access role (owner/admin/agent). Confined roles
    # (user/customer) see only owned + assigned. Mirrors ensure_repo_access — so a workspace
    # admin/agent who owns no repo and has no explicit grant still sees the workspace's projects
    # (the previous owner-OR-member-only filter hid every project from them).
    visible_ids = listable_repo_ids_for_user(db, current_user)
    query = query.filter(Repository.id.in_(visible_ids) if visible_ids else False)

    total = query.count()
    repositories = query.offset(skip).limit(limit).all()

    return RepositoryListResponse(
        repositories=[RepositoryResponse.from_orm(repo) for repo in repositories],
        total=total,
        skip=skip,
        limit=limit
    )


@router.post("", response_model=RepositoryResponse, status_code=status.HTTP_201_CREATED)
async def create_repository(
    repository_data: RepositoryCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Create a new repository."""

    # Check if repository name already exists for this user
    existing = db.query(Repository).filter(
        Repository.owner_id == current_user.id,
        Repository.name == repository_data.name
    ).first()

    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Repository with this name already exists"
        )

    # If a workspace is requested, the creator must have full access to it (so a repo
    # can't be slipped into a workspace the user can't administer). The repo is still
    # owned by the creator, but becomes visible to every full-access member of the workspace.
    data = repository_data.dict()
    workspace_id = data.pop("workspace_id", None)
    if workspace_id is not None:
        ensure_workspace_full_access(db, workspace_id, current_user)

    # Create repository
    repository = Repository(
        **data,
        owner_id=current_user.id,
        workspace_id=workspace_id,
    )
    db.add(repository)
    db.commit()
    db.refresh(repository)

    try:  # FGA placement: repo#owner (+ repo#workspace when in a workspace). No-op while off.
        from ..rbac import fga
        slug = None
        if repository.workspace_id:
            w = db.query(Workspace).filter(Workspace.id == repository.workspace_id).first()
            slug = w.slug if w else None
        fga.set_repo_placement(repository.id, current_user.username, slug=slug)
    except Exception:
        pass

    return RepositoryResponse.from_orm(repository)


@router.get("/{owner}/{repo}", response_model=RepositoryResponse)
async def get_repository(
    owner: str,
    repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Get a repository by owner and name."""

    # Find the repository
    repository = db.query(Repository)\
        .join(User, Repository.owner_id == User.id)\
        .filter(User.username == owner, Repository.name == repo)\
        .first()

    if not repository:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Repository not found"
        )

    # Owner, full-access roles, or an assigned confined member may view it.
    ensure_repo_access(repository, current_user, db)

    return RepositoryResponse.from_orm(repository)


@router.get("/{owner}/{repo}/teams")
async def list_repo_workspace_teams(
    owner: str,
    repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Teams in this repo's workspace — used by the share dialog to offer team grantees.
    Empty when the repo isn't in a workspace."""
    from ..models.team import Team

    repository = (
        db.query(Repository).join(User, Repository.owner_id == User.id)
        .filter(User.username == owner, Repository.name == repo).first()
    )
    if not repository:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")
    ensure_repo_access(repository, current_user, db)
    if not repository.workspace_id:
        return []
    teams = db.query(Team).filter(Team.workspace_id == repository.workspace_id).order_by(Team.name).all()
    return [{"id": str(t.id), "name": t.name} for t in teams]


@router.get("/{owner}/{repo}/members")
async def list_repository_members(
    owner: str,
    repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Users assignable to issues in this repo, WITH ids — powers the assignee picker.

    Sourced from the repo owner + the repo's workspace team (workspace owner + RBAC
    members) + any repo-confined members (RepositoryMember). Returns
    ``[{id, username, avatar_url}]`` deduped and sorted by username.
    """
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

    user_ids = {repository.owner_id}
    usernames: set[str] = set()

    if repository.workspace_id:
        ws = db.query(Workspace).filter(Workspace.id == repository.workspace_id).first()
        if ws is not None:
            if ws.owner_id:
                user_ids.add(ws.owner_id)
            for m in get_workspace_members(ws.slug):
                if m.get("username"):
                    usernames.add(m["username"])

    # Repo-confined members (user/customer roles granted directly on this repo).
    for (uid,) in db.query(RepositoryMember.user_id).filter(
        RepositoryMember.repository_id == repository.id
    ):
        user_ids.add(uid)

    conds = [User.id.in_(user_ids)]
    if usernames:
        conds.append(User.username.in_(usernames))
    users = db.query(User).filter(or_(*conds)).all()

    by_id = {u.id: u for u in users}
    return [
        {
            "id": str(u.id),
            "username": u.username,
            "avatar_url": getattr(u, "avatar_url", None),
        }
        for u in sorted(by_id.values(), key=lambda u: (u.username or "").lower())
    ]


@router.patch("/{owner}/{repo}", response_model=RepositoryResponse)
async def update_repository(
    owner: str,
    repo: str,
    repository_data: RepositoryUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Update a repository."""

    # Find the repository
    repository = db.query(Repository)\
        .join(User, Repository.owner_id == User.id)\
        .filter(User.username == owner, Repository.name == repo)\
        .first()

    if not repository:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Repository not found"
        )

    # Check permissions
    if repository.owner_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only repository owner can update"
        )

    # Update fields. Moving the repo INTO a workspace requires full access to that
    # workspace; detaching (workspace_id=null) is the owner's prerogative.
    update_data = repository_data.dict(exclude_unset=True)
    # Renaming: the name is unique per owner, so say so plainly instead of letting the database's
    # unique constraint turn it into a 500. (Same name → nothing to check.)
    new_name = update_data.get("name")
    if new_name is not None and new_name != repository.name:
        taken = db.query(Repository.id).filter(
            Repository.owner_id == repository.owner_id,
            Repository.name == new_name,
            Repository.id != repository.id,
        ).first()
        if taken:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"You already have a project named '{new_name}'",
            )
    if update_data.get("workspace_id") is not None:
        ensure_workspace_full_access(db, update_data["workspace_id"], current_user)
    old_ws_id = repository.workspace_id
    for field, value in update_data.items():
        setattr(repository, field, value)

    db.commit()
    db.refresh(repository)

    if "workspace_id" in update_data:
        try:  # keep the FGA repo#workspace tuple in sync on attach/detach (no-op while off)
            from ..rbac import fga
            new_ws_id = repository.workspace_id
            if old_ws_id and old_ws_id != new_ws_id:
                oldw = db.query(Workspace).filter(Workspace.id == old_ws_id).first()
                if oldw:
                    fga.write(deletes=[fga.Tuple(fga.ws(oldw.slug), "workspace", fga.repo(repository.id))])
            if new_ws_id:
                neww = db.query(Workspace).filter(Workspace.id == new_ws_id).first()
                if neww:
                    fga.set_repo_placement(repository.id, current_user.username, slug=neww.slug)
        except Exception:
            pass

    return RepositoryResponse.from_orm(repository)


@router.delete("/{owner}/{repo}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_repository(
    owner: str,
    repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Delete a repository."""

    # Find the repository
    repository = db.query(Repository)\
        .join(User, Repository.owner_id == User.id)\
        .filter(User.username == owner, Repository.name == repo)\
        .first()

    if not repository:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Repository not found"
        )

    # Check permissions
    if repository.owner_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only repository owner can delete"
        )

    # Delete repository (cascades to related entities)
    db.delete(repository)
    db.commit()

    return