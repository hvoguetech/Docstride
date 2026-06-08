"""Pydantic schemas for request/response models."""

from .auth import (
    UserCreate,
    UserLogin,
    UserResponse,
    TokenResponse,
    RefreshTokenRequest
)
from .repository import (
    RepositoryCreate,
    RepositoryUpdate,
    RepositoryResponse,
    RepositoryListResponse
)
from .issue import (
    IssueCreate,
    IssueUpdate,
    IssueResponse,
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
from .group import (
    GroupCreate,
    GroupUpdate,
    GroupMove,
    GroupResponse,
    GroupTreeNode,
    GroupListResponse
)
from .release import (
    ReleaseCreate,
    ReleaseUpdate,
    ReleaseShip,
    ReleaseResponse,
    ReleaseListResponse
)
from .project import (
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

__all__ = [
    # Auth
    "UserCreate",
    "UserLogin",
    "UserResponse",
    "TokenResponse",
    "RefreshTokenRequest",
    # Repository
    "RepositoryCreate",
    "RepositoryUpdate",
    "RepositoryResponse",
    "RepositoryListResponse",
    # Issue
    "IssueCreate",
    "IssueUpdate",
    "IssueResponse",
    "IssueListResponse",
    "LabelCreate",
    "LabelResponse",
    "MilestoneCreate",
    "MilestoneUpdate",
    "MilestoneResponse",
    "CommentCreate",
    "CommentUpdate",
    "CommentResponse",
    # Group
    "GroupCreate",
    "GroupUpdate",
    "GroupMove",
    "GroupResponse",
    "GroupTreeNode",
    "GroupListResponse",
    # Release
    "ReleaseCreate",
    "ReleaseUpdate",
    "ReleaseShip",
    "ReleaseResponse",
    "ReleaseListResponse",
    # Project
    "ProjectCreate",
    "ProjectUpdate",
    "ProjectResponse",
    "ProjectListResponse",
    "ProjectColumnCreate",
    "ProjectColumnUpdate",
    "ProjectColumnResponse",
    "ProjectCardCreate",
    "ProjectCardUpdate",
    "ProjectCardMove",
    "ProjectCardResponse"
]