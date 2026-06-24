"""SQLAlchemy models."""

from .user import User
from .workspace import Workspace
from .repository import Repository
from .issue import Issue, Label, Milestone, Comment
from .issue_dependency import IssueDependency
from .issue_event import IssueEvent
from .group import Group
from .release import Release
from .project import Project, ProjectColumn, ProjectCard
from .document import Folder, Document, DocumentRevision, DocumentLockLog, DocumentReview, DocumentComment, ReviewStatus, SpecReadiness, SPEC_READINESS_TRANSITIONS, SpecSection, DocumentChunk, DocumentVerification
from .file import FileAsset, FileVersion
from .artifact import Artifact, ARTIFACT_OWNER_TYPES, ARTIFACT_KINDS, ARTIFACT_STATES
from .reference import (
    issue_document_table,
    issue_file_table,
    document_reference_table,
    project_document_table,
    release_document_table,
    milestone_document_table,
    group_document_table,
)
from .automation import AutomationRule, AutomationExecution
from .linked_pr import LinkedPullRequest
from .gate import TransitionGate
from .agent_trace import AgentRun, AgentTraceEvent, RunBead, AgentEventAnnotation, RUN_STATUSES, EVENT_TYPES
# BeadMapping import removed — mappings now live in Dolt via external_ref on the issues table.
# The bead_mappings table still exists in the DB but is no longer used.

# Configure relationships after all models are loaded
from .group import _configure_group_relationships
_configure_group_relationships()

__all__ = [
    "User",
    "Workspace",
    "Repository",
    "Issue",
    "IssueDependency",
    "IssueEvent",
    "Label",
    "Milestone",
    "Comment",
    "Group",
    "Release",
    "Project",
    "ProjectColumn",
    "ProjectCard",
    "Folder",
    "Document",
    "DocumentRevision",
    "DocumentLockLog",
    "DocumentReview",
    "DocumentComment",
    "ReviewStatus",
    "SpecReadiness",
    "SPEC_READINESS_TRANSITIONS",
    "SpecSection",
    "DocumentChunk",
    "DocumentVerification",
    "FileAsset",
    "FileVersion",
    "Artifact",
    "ARTIFACT_OWNER_TYPES",
    "ARTIFACT_KINDS",
    "ARTIFACT_STATES",
    "issue_document_table",
    "issue_file_table",
    "document_reference_table",
    "project_document_table",
    "release_document_table",
    "milestone_document_table",
    "group_document_table",
    "AutomationRule",
    "AutomationExecution",
    "LinkedPullRequest",
    "TransitionGate",
    "AgentRun",
    "AgentTraceEvent",
    "RunBead",
    "AgentEventAnnotation",
    "RUN_STATUSES",
    "EVENT_TYPES",
]