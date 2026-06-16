"""Project API routes for Kanban boards."""

from typing import List
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session, joinedload

from ..core.database import get_db
from ..core.access import ensure_repo_access
from ..middleware.auth import get_current_user
from ..models.user import User
from ..models.repository import Repository
from ..models.project import Project, ProjectColumn, ProjectCard
from ..models.issue import Issue
from ..services.event_bus import event_bus
from ..schemas.project import (
    ProjectCreate,
    ProjectUpdate,
    ProjectResponse,
    ProjectListResponse,
    ProjectColumnCreate,
    ProjectColumnUpdate,
    ProjectColumnResponse,
    ProjectCardCreate,
    ProjectCardUpdate,
    ProjectCardMove,
    ProjectCardResponse
)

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


# Projects endpoints

@router.get("", response_model=ProjectListResponse)
async def list_projects(
    owner: str,
    repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """List all projects in a repository."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    projects = db.query(Project)\
        .filter(Project.repository_id == repository.id)\
        .order_by(Project.created_at.desc())\
        .all()

    return ProjectListResponse(
        projects=[ProjectResponse.from_orm(project) for project in projects],
        total=len(projects)
    )


@router.post("", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
async def create_project(
    owner: str,
    repo: str,
    project_data: ProjectCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Create a new project."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    # Create project
    project = Project(**project_data.dict(), repository_id=repository.id)
    db.add(project)
    db.flush()

    # Create default columns
    default_columns = [
        {"name": "To Do", "position": 0},
        {"name": "In Progress", "position": 1},
        {"name": "Done", "position": 2}
    ]

    for col_data in default_columns:
        column = ProjectColumn(
            **col_data,
            project_id=project.id
        )
        db.add(column)

    db.commit()
    db.refresh(project)

    # Reload with columns
    project = db.query(Project)\
        .options(joinedload(Project.columns))\
        .filter(Project.id == project.id)\
        .first()

    return ProjectResponse.from_orm(project)


@router.get("/{project_id}", response_model=ProjectResponse)
async def get_project(
    owner: str,
    repo: str,
    project_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Get a project with all columns and cards."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    project = db.query(Project)\
        .options(
            joinedload(Project.columns).joinedload(ProjectColumn.cards).joinedload(ProjectCard.issue)
        )\
        .filter(
            Project.id == project_id,
            Project.repository_id == repository.id
        ).first()

    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found"
        )

    return ProjectResponse.from_orm(project)


@router.patch("/{project_id}", response_model=ProjectResponse)
async def update_project(
    owner: str,
    repo: str,
    project_id: str,
    project_data: ProjectUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Update a project."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    project = db.query(Project).filter(
        Project.id == project_id,
        Project.repository_id == repository.id
    ).first()

    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found"
        )

    # Update fields
    update_dict = project_data.dict(exclude_unset=True)
    for field, value in update_dict.items():
        setattr(project, field, value)

    db.commit()
    db.refresh(project)

    return ProjectResponse.from_orm(project)


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_project(
    owner: str,
    repo: str,
    project_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Delete a project."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    project = db.query(Project).filter(
        Project.id == project_id,
        Project.repository_id == repository.id
    ).first()

    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found"
        )

    # Delete project (cascades to columns and cards)
    db.delete(project)
    db.commit()


# Columns endpoints

@router.post("/{project_id}/columns", response_model=ProjectColumnResponse, status_code=status.HTTP_201_CREATED)
async def create_column(
    owner: str,
    repo: str,
    project_id: str,
    column_data: ProjectColumnCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Create a new column."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    # Verify project exists
    project = db.query(Project).filter(
        Project.id == project_id,
        Project.repository_id == repository.id
    ).first()

    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found"
        )

    column = ProjectColumn(**column_data.dict(), project_id=project_id)
    db.add(column)
    db.commit()
    db.refresh(column)

    return ProjectColumnResponse.from_orm(column)


@router.patch("/columns/{column_id}", response_model=ProjectColumnResponse)
async def update_column(
    owner: str,
    repo: str,
    column_id: str,
    column_data: ProjectColumnUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Update a column."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    # Get column and verify access through project
    column = db.query(ProjectColumn)\
        .join(Project, ProjectColumn.project_id == Project.id)\
        .filter(
            ProjectColumn.id == column_id,
            Project.repository_id == repository.id
        ).first()

    if not column:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Column not found"
        )

    # Update fields
    update_dict = column_data.dict(exclude_unset=True)
    for field, value in update_dict.items():
        setattr(column, field, value)

    db.commit()
    db.refresh(column)

    return ProjectColumnResponse.from_orm(column)


@router.delete("/columns/{column_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_column(
    owner: str,
    repo: str,
    column_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Delete a column."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    # Get column and verify access
    column = db.query(ProjectColumn)\
        .join(Project, ProjectColumn.project_id == Project.id)\
        .filter(
            ProjectColumn.id == column_id,
            Project.repository_id == repository.id
        ).first()

    if not column:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Column not found"
        )

    # Delete column (cascades to cards)
    db.delete(column)
    db.commit()


# Cards endpoints

@router.post("/columns/{column_id}/cards", response_model=ProjectCardResponse, status_code=status.HTTP_201_CREATED)
async def create_card(
    owner: str,
    repo: str,
    column_id: str,
    card_data: ProjectCardCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Create a new card."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    # Verify column exists and user has access
    column = db.query(ProjectColumn)\
        .join(Project, ProjectColumn.project_id == Project.id)\
        .filter(
            ProjectColumn.id == column_id,
            Project.repository_id == repository.id
        ).first()

    if not column:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Column not found"
        )

    # If linking to an issue, verify it exists in this repository
    if card_data.issue_id:
        issue = db.query(Issue).filter(
            Issue.id == card_data.issue_id,
            Issue.repository_id == repository.id
        ).first()
        if not issue:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Issue not found"
            )

    card = ProjectCard(**card_data.dict(), column_id=column_id)
    db.add(card)
    db.commit()
    db.refresh(card)

    # Emit automation event so card_created rules fire.
    await event_bus.emit("card_created", {
        "card": {"id": str(card.id), "issue_id": str(card.issue_id) if card.issue_id else None},
        "column": {"id": str(column.id), "name": column.name},
        "project": {"id": str(column.project_id)},
        "actor": {"id": str(current_user.id), "username": current_user.username},
        "repository": {"id": str(repository.id)},
    })

    return ProjectCardResponse.from_orm(card)


@router.patch("/cards/{card_id}", response_model=ProjectCardResponse)
async def update_card(
    owner: str,
    repo: str,
    card_id: str,
    card_data: ProjectCardUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Update a card."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    # Get card and verify access
    card = db.query(ProjectCard)\
        .join(ProjectColumn, ProjectCard.column_id == ProjectColumn.id)\
        .join(Project, ProjectColumn.project_id == Project.id)\
        .filter(
            ProjectCard.id == card_id,
            Project.repository_id == repository.id
        ).first()

    if not card:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Card not found"
        )

    # Update fields
    update_dict = card_data.dict(exclude_unset=True)
    for field, value in update_dict.items():
        setattr(card, field, value)

    db.commit()
    db.refresh(card)

    return ProjectCardResponse.from_orm(card)


@router.patch("/cards/{card_id}/move", response_model=ProjectCardResponse)
async def move_card(
    owner: str,
    repo: str,
    card_id: str,
    move_data: ProjectCardMove,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Move a card to a different column."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    # Get card and verify access
    card = db.query(ProjectCard)\
        .join(ProjectColumn, ProjectCard.column_id == ProjectColumn.id)\
        .join(Project, ProjectColumn.project_id == Project.id)\
        .filter(
            ProjectCard.id == card_id,
            Project.repository_id == repository.id
        ).first()

    if not card:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Card not found"
        )

    # Verify target column exists in same project
    target_column = db.query(ProjectColumn)\
        .join(Project, ProjectColumn.project_id == Project.id)\
        .filter(
            ProjectColumn.id == move_data.column_id,
            Project.repository_id == repository.id
        ).first()

    if not target_column:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Target column not found"
        )

    # Capture source column (for the event payload) before moving.
    source_column = db.query(ProjectColumn).filter(
        ProjectColumn.id == card.column_id
    ).first()
    from_column_name = source_column.name if source_column else None

    # Move card
    card.column_id = move_data.column_id
    card.position = move_data.position

    db.commit()
    db.refresh(card)

    # Emit automation event so card_moved rules fire.
    await event_bus.emit("card_moved", {
        "card": {"id": str(card.id), "issue_id": str(card.issue_id) if card.issue_id else None},
        "from_column": from_column_name,
        "to_column": target_column.name,
        "project": {"id": str(target_column.project_id)},
        "actor": {"id": str(current_user.id), "username": current_user.username},
        "repository": {"id": str(repository.id)},
    })

    return ProjectCardResponse.from_orm(card)


@router.delete("/cards/{card_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_card(
    owner: str,
    repo: str,
    card_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Delete a card."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    # Get card and verify access
    card = db.query(ProjectCard)\
        .join(ProjectColumn, ProjectCard.column_id == ProjectColumn.id)\
        .join(Project, ProjectColumn.project_id == Project.id)\
        .filter(
            ProjectCard.id == card_id,
            Project.repository_id == repository.id
        ).first()

    if not card:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Card not found"
        )

    # Delete card
    db.delete(card)
    db.commit()