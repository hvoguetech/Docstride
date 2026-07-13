"""Repository API routes."""

from typing import List
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from sqlalchemy import or_

from ..core.database import get_db
from ..core.access import ensure_repo_access, ensure_workspace_full_access
from ..middleware.auth import get_current_user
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

    # Return repositories the user owns or has been explicitly granted access to
    # (confined user/customer roles). Full workspace visibility for admins is via
    # the workspace dashboard, which scopes with accessible_repo_ids.
    assigned_ids = [
        rm.repository_id
        for rm in db.query(RepositoryMember.repository_id)
        .filter(RepositoryMember.user_id == current_user.id)
        .all()
    ]
    query = query.filter(
        or_(
            Repository.owner_id == current_user.id,
            Repository.id.in_(assigned_ids) if assigned_ids else False,
        )
    )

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


@router.get("/{owner}/{repo}/members")
async def list_repository_members(
    owner: str,
    repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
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
    if update_data.get("workspace_id") is not None:
        ensure_workspace_full_access(db, update_data["workspace_id"], current_user)
    for field, value in update_data.items():
        setattr(repository, field, value)

    db.commit()
    db.refresh(repository)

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