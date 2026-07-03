"""Project related Pydantic schemas."""

from datetime import datetime
from typing import Optional, List
from pydantic import BaseModel, Field
import uuid

from ..models.project import ProjectState


class ProjectCardBase(BaseModel):
    """Base schema for project cards."""
    note: Optional[str] = None
    position: int = 0


class ProjectCardCreate(ProjectCardBase):
    """Schema for project card creation."""
    issue_id: Optional[uuid.UUID] = None


class ProjectCardUpdate(BaseModel):
    """Schema for project card updates."""
    note: Optional[str] = None
    position: Optional[int] = None
    issue_id: Optional[uuid.UUID] = None


class ProjectCardMove(BaseModel):
    """Schema for moving project cards."""
    column_id: uuid.UUID
    position: int = 0


class CardIssueResponse(BaseModel):
    """Minimal issue schema for project cards."""
    id: uuid.UUID
    number: int
    title: str
    type: str = "task"  # work type: task | bug | feature | epic | chore | ticket
    state: str
    priority: str

    class Config:
        from_attributes = True


class ProjectCardResponse(ProjectCardBase):
    """Schema for project card response."""
    id: uuid.UUID
    column_id: uuid.UUID
    issue_id: Optional[uuid.UUID] = None
    created_at: datetime
    updated_at: datetime

    # Nested issue data (if linked)
    issue: Optional[CardIssueResponse] = None

    class Config:
        from_attributes = True


class ProjectColumnBase(BaseModel):
    """Base schema for project columns."""
    name: str = Field(..., min_length=1, max_length=100)
    position: int = 0


class ProjectColumnCreate(ProjectColumnBase):
    """Schema for project column creation."""
    pass


class ProjectColumnUpdate(BaseModel):
    """Schema for project column updates."""
    name: Optional[str] = Field(None, min_length=1, max_length=100)
    position: Optional[int] = None


class ProjectColumnResponse(ProjectColumnBase):
    """Schema for project column response."""
    id: uuid.UUID
    project_id: uuid.UUID
    created_at: datetime
    updated_at: datetime

    # Cards in this column
    cards: List[ProjectCardResponse] = []

    class Config:
        from_attributes = True


class ProjectBase(BaseModel):
    """Base schema for projects."""
    name: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = None


class ProjectCreate(ProjectBase):
    """Schema for project creation."""
    pass


class ProjectUpdate(BaseModel):
    """Schema for project updates."""
    name: Optional[str] = Field(None, min_length=1, max_length=255)
    description: Optional[str] = None
    state: Optional[ProjectState] = None


class ProjectResponse(ProjectBase):
    """Schema for project response."""
    id: uuid.UUID
    repository_id: Optional[uuid.UUID] = None
    workspace_id: Optional[uuid.UUID] = None
    state: ProjectState
    created_at: datetime
    updated_at: datetime

    # Columns in this project
    columns: List[ProjectColumnResponse] = []

    class Config:
        from_attributes = True


class ProjectListResponse(BaseModel):
    """Schema for project list response."""
    projects: List[ProjectResponse]
    total: int