"""Repository API routes."""

from typing import List
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from sqlalchemy import or_

from ..core.database import get_db
from ..middleware.auth import get_current_user
from ..models.user import User
from ..models.repository import Repository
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

    # For now, only return user's own repositories
    # TODO: Add collaborator access when implemented
    query = query.filter(Repository.owner_id == current_user.id)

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

    # Create repository
    repository = Repository(
        **repository_data.dict(),
        owner_id=current_user.id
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

    # Check access permissions
    # For now, only owner can access
    # TODO: Add collaborator access when implemented
    if repository.owner_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied"
        )

    return RepositoryResponse.from_orm(repository)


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

    # Update fields
    update_data = repository_data.dict(exclude_unset=True)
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