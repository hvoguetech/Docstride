"""Issue related Pydantic schemas."""

from datetime import date, datetime
from typing import Optional, List
from pydantic import BaseModel, Field, field_validator
import uuid

from ..models.issue import IssueState, IssuePriority


class LabelBase(BaseModel):
    """Base schema for labels."""
    name: str = Field(..., min_length=1, max_length=50)
    description: Optional[str] = None
    color: str = Field(..., pattern="^#[0-9A-Fa-f]{6}$")


class LabelCreate(LabelBase):
    """Schema for label creation."""
    pass


class LabelResponse(LabelBase):
    """Schema for label response."""
    id: uuid.UUID
    repository_id: uuid.UUID
    created_at: datetime
    # How many issues carry the label (filled by the label list; None elsewhere).
    issue_count: Optional[int] = None

    class Config:
        from_attributes = True


class MilestoneBase(BaseModel):
    """Base schema for milestones."""
    title: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = None
    start_date: Optional[datetime] = None
    due_date: Optional[datetime] = None
    is_sprint: bool = False


class MilestoneCreate(MilestoneBase):
    """Schema for milestone creation."""
    release_id: Optional[uuid.UUID] = None
    workspace_id: Optional[uuid.UUID] = None


class MilestoneUpdate(BaseModel):
    """Schema for milestone updates."""
    title: Optional[str] = Field(None, min_length=1, max_length=255)
    description: Optional[str] = None
    state: Optional[IssueState] = None
    start_date: Optional[datetime] = None
    due_date: Optional[datetime] = None
    is_sprint: Optional[bool] = None
    release_id: Optional[uuid.UUID] = None


class MilestoneResponse(MilestoneBase):
    """Schema for milestone response."""
    id: uuid.UUID
    repository_id: Optional[uuid.UUID] = None
    workspace_id: Optional[uuid.UUID] = None
    release_id: Optional[uuid.UUID] = None
    state: IssueState
    external_ref: Optional[str] = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class IssueBase(BaseModel):
    """Base schema for issues."""
    title: str = Field(..., min_length=1, max_length=255)
    body: Optional[str] = None
    priority: IssuePriority = IssuePriority.NORMAL


def _valid_issue_type(v: Optional[str]) -> Optional[str]:
    from ..models.issue import ISSUE_TYPES
    if v is None:
        return v
    v = v.strip().lower()
    if v not in ISSUE_TYPES:
        raise ValueError(f"type must be one of {', '.join(ISSUE_TYPES)}")
    return v


def _priority_alias(v):
    """Accept "urgent" (a common name, and what older agent docs said) as "critical"."""
    if isinstance(v, str) and v.strip().lower() == "urgent":
        return IssuePriority.CRITICAL
    return v


class IssueCreate(IssueBase):
    """Schema for issue creation."""
    type: Optional[str] = None   # task | bug | feature | epic | chore | ticket (default task)
    label_ids: List[uuid.UUID] = []
    assignee_ids: List[uuid.UUID] = []
    milestone_id: Optional[uuid.UUID] = None
    release_id: Optional[uuid.UUID] = None
    group_ids: List[uuid.UUID] = []
    attachment_ids: List[uuid.UUID] = []  # uploaded attachments to link to the issue body
    folder_ids: List[uuid.UUID] = []      # whole folders to attach at creation (atlas #255)
    due_date: Optional[date] = None
    estimate: Optional[int] = Field(None, ge=0, le=100)   # size in points
    # Idempotency for agents: if an issue with this key exists in the repo, it's returned instead.
    creation_key: Optional[str] = Field(None, max_length=80)

    _v_type = field_validator("type")(_valid_issue_type)
    _v_priority = field_validator("priority", mode="before")(_priority_alias)


class IssueUpdate(BaseModel):
    """Schema for issue updates."""
    title: Optional[str] = Field(None, min_length=1, max_length=255)
    body: Optional[str] = None
    state: Optional[IssueState] = None
    # A status key of the repository (GET /repos/{owner}/{repo}/statuses). "closed" closes the issue; any other
    # status on a closed issue reopens it. People can't pick a hidden status.
    status: Optional[str] = Field(None, min_length=1, max_length=20)
    priority: Optional[IssuePriority] = None
    type: Optional[str] = None   # task | bug | feature | epic | chore | ticket
    label_ids: Optional[List[uuid.UUID]] = None
    assignee_ids: Optional[List[uuid.UUID]] = None
    milestone_id: Optional[uuid.UUID] = None
    release_id: Optional[uuid.UUID] = None
    group_ids: Optional[List[uuid.UUID]] = None
    # Send null to clear either one.
    due_date: Optional[date] = None
    estimate: Optional[int] = Field(None, ge=0, le=100)
    # Optimistic concurrency (atlas #347): if provided, the update is rejected 409 unless it
    # matches the issue's current version. Omit it to opt out (backward compatible).
    expected_version: Optional[int] = None
    # Attachments to ADD to the issue body (files, version-pinned documents, links) — already
    # created via /attachments (upload) or /attachments/{from-file,document,link}.
    attachment_ids: Optional[List[uuid.UUID]] = None

    _v_type = field_validator("type")(_valid_issue_type)
    _v_priority = field_validator("priority", mode="before")(_priority_alias)


class AuthorRef(BaseModel):
    """Who wrote an issue or comment — a person or an agent (the issue page shows the name + an agent
    badge instead of guessing from the assignee list)."""
    id: uuid.UUID
    username: str
    avatar_url: Optional[str] = None
    user_type: Optional[str] = None

    class Config:
        from_attributes = True


class AssigneeResponse(BaseModel):
    """Minimal user schema for issue assignees."""
    id: uuid.UUID
    username: str
    email: str
    avatar_url: Optional[str] = None
    user_type: Optional[str] = None   # "agent" for an agent routed to the issue

    class Config:
        from_attributes = True


class IssueRef(BaseModel):
    """Lightweight reference to a related issue — used for parent/child hierarchy edges
    (issue_dependencies of type='parent') without pulling the full IssueResponse."""
    id: uuid.UUID
    number: int
    title: str
    type: str = "task"
    state: IssueState
    status: Optional[str] = None

    class Config:
        from_attributes = True


class IssueResponse(IssueBase):
    """Schema for issue response."""
    id: uuid.UUID
    repository_id: uuid.UUID
    number: int
    identifier: Optional[str] = None  # the issue ID, e.g. DP-9 (project identifier + number)
    type: str = "task"  # work type: task | bug | feature | epic | chore | ticket
    state: IssueState
    status: Optional[str] = None  # board status: a status key of the repository (GET .../statuses)
    # Who last set the status: "person" | "agent" | "auto" (None: not recorded), by whom, when and why.
    status_source: Optional[str] = None
    status_set_by: Optional[str] = None
    status_set_at: Optional[datetime] = None
    status_note: Optional[str] = None
    author_id: uuid.UUID
    author: Optional[AuthorRef] = None
    milestone_id: Optional[uuid.UUID] = None
    release_id: Optional[uuid.UUID] = None
    closed_at: Optional[datetime] = None
    due_date: Optional[date] = None
    estimate: Optional[int] = None
    external_ref: Optional[str] = None
    created_via: Optional[str] = None  # "agent" | "human" — how the issue was created
    created_at: datetime
    updated_at: datetime
    version: int = 1   # optimistic-concurrency version (echo back as expected_version to update safely)

    # Lock state (agent working an issue)
    is_locked: bool = False
    locked_by_id: Optional[uuid.UUID] = None
    locked_at: Optional[datetime] = None
    lock_reason: Optional[str] = None

    # Nested relationships
    labels: List[LabelResponse] = []
    assignees: List[AssigneeResponse] = []
    milestone: Optional[MilestoneResponse] = None
    attachments: List[dict] = []  # files attached to the issue body (populated by the handler)

    # Hierarchy edges (issue_dependencies type='parent'): the epic/parent this issue rolls
    # up to, plus its direct children. Populated by the detail handler (not from_orm) since
    # they come from the dependency graph, not a column — default empty on the list endpoint.
    parent: Optional[IssueRef] = None
    children: List[IssueRef] = []

    # Agent work journal (single-issue GET only): {total, done, open}; {version, rollup}; latest progress.
    subtasks: Optional[dict] = None
    plan: Optional[dict] = None
    agent_activity: Optional[dict] = None
    # Latest update from each agent that reported on this issue (agent-readiness M5).
    agent_lanes: Optional[list] = None

    class Config:
        from_attributes = True


class IssueListResponse(BaseModel):
    """Schema for issue list response."""
    issues: List[IssueResponse]
    total: int
    skip: int
    limit: int
    # Set when a filter named a group/release that doesn't exist: {"group": "<name>"}.
    unknown_filter: Optional[dict] = None


class CommentBase(BaseModel):
    """Base schema for comments."""
    body: str = Field(..., min_length=1)


class CommentCreate(CommentBase):
    """Schema for comment creation."""
    attachment_ids: List[uuid.UUID] = []  # uploaded attachments to link to this comment
    # Comment on a plan step (agent work journal): shows under the step and reaches the agent via
    # get_feedback.
    step_id: Optional[uuid.UUID] = None
    # A reply to this comment (replies to a reply attach to its top-level comment).
    parent_id: Optional[uuid.UUID] = None


class CommentUpdate(BaseModel):
    """Schema for comment updates."""
    body: str = Field(..., min_length=1)


class CommentResponse(CommentBase):
    """Schema for comment response."""
    id: uuid.UUID
    issue_id: uuid.UUID
    author_id: uuid.UUID
    author: Optional[AuthorRef] = None
    created_at: datetime
    updated_at: datetime
    attachments: List[dict] = []  # files attached to this comment (populated by the handler)
    # Agent work journal: comment | progress | question | answer, plus its metadata and whether an
    # agent marked it addressed.
    kind: str = "comment"
    meta: Optional[dict] = None
    addressed_at: Optional[datetime] = None
    addressed_by_id: Optional[uuid.UUID] = None
    parent_id: Optional[uuid.UUID] = None          # set on replies
    reactions: List[dict] = []                     # [{emoji, count, mine, users}] (populated by the handler)

    class Config:
        from_attributes = True