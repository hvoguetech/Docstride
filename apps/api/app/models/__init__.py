"""SQLAlchemy models."""

from .user import User
from .workspace import Workspace
from .repository import Repository, RepositoryMember, RepositoryIdentifierAlias
from .connected_repo import ConnectedRepo, SCAN_STATUSES, INDEX_STATUSES
from .issue import Issue, Label, Milestone, Comment
from .issue_plan import IssuePlanStep, PLAN_STEP_STATUSES
from .progress_sink import ProgressSink, SINK_KINDS, SINK_EVENTS
from .notification import Notification
from .orchestration import CommandSchedule, EventOutbox, IdempotencyKey
from .track import Track, PhaseTemplate
from .round import IssueRound, Handoff
from .check import Check
from .feedback import FeedbackItem
from .feedback_type import FeedbackType
from .repository_status import RepositoryStatus
from .issue_subscriber import IssueSubscriber
from .issue_reaction import IssueReaction
from .issue_status_period import IssueStatusPeriod
from .saved_view import SavedView
from .issue_template import IssueTemplate
from .user_favorite import UserFavorite
from .comment_reaction import CommentReaction
from .issue_file import IssueFileLook, IssueFileRead, WorkInput, WORK_OUTPUT_KINDS
from .issue_dependency import IssueDependency
from .issue_event import IssueEvent
from .issue_view import IssueView
from .document_lifecycle import VersionLabel, DocumentVersionLabel, DocumentStage, GitHubDocMirror
from .issue_carryover import IssueCarryover
from .issue_embedding import IssueEmbedding
from .mention import Mention, MENTION_SOURCE_TYPES
from .attachment import Attachment, ATTACHMENT_SOURCE_TYPES
from .note import Note, NOTE_SOURCES
from .group import Group
from .release import Release, ReleaseEvent
from .project import Project, ProjectColumn, ProjectCard
from .document import Folder, Document, DocumentRevision, DocumentLockLog, DocumentReview, DocumentComment, DocumentCommentReaction, DocumentSuggestion, SUGGESTION_STATUSES, DocumentAnnotation, ANNOTATION_STATUSES, DocumentEnhancement, ENHANCEMENT_STATUSES, ReviewStatus, SpecReadiness, SPEC_READINESS_TRANSITIONS, SpecSection, DocumentChunk, DocumentVerification, DocumentSignoff, SpecQuestion, SPEC_QUESTION_SOURCES, SPEC_QUESTION_STATUSES, SPEC_QUESTION_CLASSIFICATIONS
from .file import FileAsset, FileVersion
from .pdf_annotation import PdfAnnotation, ANNOTATION_TYPES
from .artifact import Artifact, ArtifactFixedIssue, ArtifactRead, ARTIFACT_OWNER_TYPES, ARTIFACT_KINDS, ARTIFACT_STATES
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
from .proposal import Proposal, PROPOSAL_KINDS, PROPOSAL_STATUSES
from .term_alias import TermAlias
from .term_resolution import TermResolution
from .term_definition import TermDefinition, TERM_DEFINITION_STATUSES
from .term_blocklist import TermBlocklist
from .decision import Decision, DecisionApproval, DECISION_SOURCES, DECISION_STATUSES, APPROVAL_STATUSES
from .graph_scan import GraphScan, GRAPH_SCAN_KINDS
from .rich_kg_scan import RichKgScan
from .graph_quality_config import (
    GraphQualityConfig,
    GraphQualityConfigAudit,
    GRAPH_QUALITY_DEFAULTS,
    GRAPH_QUALITY_FIELDS,
    GRAPH_QUALITY_BOUNDS,
    resolve_graph_quality_policy,
)
from .change_event import ChangeEvent, CHANGE_STATUSES
from .assumption import Assumption, ASSUMPTION_STATUSES
from .spec_dependency import SpecDependency, NODE_TYPES, DEPENDENCY_KINDS
from .command import (
    Command, CommandInvocation, CommandTrigger, CommandBinding,
    INVOCATION_STATUSES, OVERRIDABLE_CAPABILITIES,
)
from .approval_workflow import (
    ApprovalWorkflow, ApprovalStage, ApprovalRun, ApprovalStageResult,
    APPROVAL_RUN_STATUSES, GATE_VERDICTS, STAGE_ACTIONS, TIMELINE_ACTIONS, WORKFLOW_DRIVERS,
)
from .linked_pr import LinkedPullRequest
from .linked_commit import LinkedCommit
from .spec_quality_score import SpecQualityScore, SPEC_QUALITY_ATTRIBUTES
from .spec_structure import SpecStructureCheck, STRUCTURE_STATUSES
from .prompt_template import PromptTemplate, PROMPT_SCOPES
from .document_category import DocumentCategory, BUILTIN_CATEGORIES
from .document_field_definition import DocumentFieldDefinition, FIELD_TYPES
from .skill import Skill, render_skill_md
from .agent_definition import AgentDefinition, NODE_TYPES, AGENT_RUNTIMES, BUILTIN_AGENTS
from .agent_role import AgentRole, BUILTIN_ROLES, CUSTOM_ROLE_KEY
from .agent_pipeline import AgentPipeline
from .pipeline_run import PipelineRun, PIPELINE_RUN_STATUSES
from .connector_connection import ConnectorConnection
from .activepieces_project import ActivepiecesProject
from .spec_pipeline_graph import SpecPipelineGraph
from .document_template import DocumentTemplate, TEMPLATE_SCOPES
from .ai_stage import AIStageConfig, AIStageOverride
from .workflow_setting import WorkflowSetting, WORKFLOW_SETTING_SCOPES
from .type_set_membership import TypeSetMembership
from .invitation import Invitation, INVITATION_STATUSES
from .tech_stack import TechStackProfile
from .repository_github_link import RepositoryGitHubLink
from .document_share import DocumentShare, SHARE_ROLES
from .document_share_link import DocumentShareLink
from .session_message import SessionMessage, SESSION_MESSAGE_ROLES
from .spec_chat_session import SpecChatSession
from .chat_session import ChatSession
from .spec_review_finding import SpecReviewFinding, REVIEW_LENSES, REVIEW_STATUSES
from .team import Team, TeamMember
from .code_chunk import CodeChunk
from .github_integration import WorkspaceGitHubConfig, WorkspaceGitHubInstall, WorkspaceGitHubOAuth
from .sync_integration import (
    WorkspaceLinearConnection,
    IssueSyncLink,
    ProjectSyncMapping,
    SYNC_PROVIDERS,
    SYNC_ENTITY_TYPES,
    SYNC_ORIGINS,
    SYNC_DIRECTIONS,
    MAPPING_DIRECTIONS,
    AUTO_CLOSE_POLICIES,
)
from .gate import TransitionGate
from .agent_trace import AgentRun, AgentTraceEvent, RunBead, AgentEventAnnotation, RUN_STATUSES, EVENT_TYPES
from .run_file_change import RunFileChange, FILE_CHANGE_KINDS
from .migration import Migration, MIGRATION_STAGES, MIGRATION_STATUSES, MIGRATION_PHASES
from .ci import (
    CIRun,
    TestCase,
    TestResult,
    compute_test_identifier,
    CI_STAGES,
    CI_RUN_SCOPES,
    CI_RUN_STATUSES,
    TEST_RESULT_STATUSES,
)
from .test_case_spec import (
    TestCaseSpec,
    TEST_CASE_SPEC_STATUSES,
    TEST_CASE_SPEC_CATEGORIES,
)
from .support import (
    SupportCustomer,
    SupportCustomerMember,
    SupportTicket,
    SupportConnector,
    SupportNotification,
    SupportCustomFieldDef,
    SUPPORT_CHANNELS,
    SUPPORT_TICKET_STATUSES,
    SUPPORT_CLASSIFICATIONS,
    SUPPORT_CONNECTOR_STATUSES,
    SUPPORT_NOTIFICATION_STATUSES,
    SUPPORT_ACK_TEMPLATES,
    SUPPORT_FIELD_TYPES,
)
from .ticket_analysis import (
    TicketAnalysis,
    TICKET_CATEGORIES,
    SEVERITIES,
    BLAST_RADII,
    CUSTOMER_TIERS,
    PRIORITIES,
    ROUTING_DESTINATIONS,
)
# BeadMapping import removed — mappings now live in Dolt via external_ref on the issues table.
# The bead_mappings table still exists in the DB but is no longer used.

# Configure relationships after all models are loaded
from .group import _configure_group_relationships
_configure_group_relationships()

__all__ = [
    "User",
    "Workspace",
    "Repository",
    "RepositoryMember",
    "RepositoryStatus",
    "IssueSubscriber",
    "IssueReaction",
    "IssueStatusPeriod",
    "UserFavorite",
    "RepositoryIdentifierAlias",
    "CommentReaction",
    "ConnectedRepo",
    "SCAN_STATUSES",
    "INDEX_STATUSES",
    "Issue",
    "IssuePlanStep",
    "IssueFileRead",
    "Notification",
    "EventOutbox",
    "CommandSchedule",
    "IdempotencyKey",
    "WorkInput",
    "ProgressSink",
    "IssueDependency",
    "IssueEvent",
    "IssueView",
    "VersionLabel",
    "DocumentVersionLabel",
    "DocumentStage",
    "GitHubDocMirror",
    "IssueCarryover",
    "IssueEmbedding",
    "Label",
    "Milestone",
    "Comment",
    "Group",
    "Release",
    "ReleaseEvent",
    "Project",
    "ProjectColumn",
    "ProjectCard",
    "Folder",
    "Document",
    "DocumentRevision",
    "DocumentLockLog",
    "DocumentReview",
    "DocumentComment",
    "DocumentCommentReaction",
    "DocumentSuggestion",
    "SUGGESTION_STATUSES",
    "DocumentAnnotation",
    "ANNOTATION_STATUSES",
    "DocumentEnhancement",
    "ENHANCEMENT_STATUSES",
    "ReviewStatus",
    "SpecReadiness",
    "SPEC_READINESS_TRANSITIONS",
    "SpecSection",
    "DocumentChunk",
    "DocumentVerification",
    "DocumentSignoff",
    "SpecQuestion",
    "SPEC_QUESTION_SOURCES",
    "SPEC_QUESTION_STATUSES",
    "SPEC_QUESTION_CLASSIFICATIONS",
    "FileAsset",
    "FileVersion",
    "PdfAnnotation",
    "Artifact",
    "ArtifactFixedIssue",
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
    "Proposal",
    "PROPOSAL_KINDS",
    "PROPOSAL_STATUSES",
    "TermAlias",
    "TermResolution",
    "TermDefinition",
    "TermBlocklist",
    "TERM_DEFINITION_STATUSES",
    "Decision",
    "DecisionApproval",
    "GraphScan",
    "RichKgScan",
    "GraphQualityConfig",
    "GraphQualityConfigAudit",
    "GRAPH_QUALITY_DEFAULTS",
    "GRAPH_QUALITY_FIELDS",
    "GRAPH_QUALITY_BOUNDS",
    "resolve_graph_quality_policy",
    "ChangeEvent",
    "Assumption",
    "SpecDependency",
    "DECISION_SOURCES",
    "DECISION_STATUSES",
    "LinkedPullRequest",
    "LinkedCommit",
    "SpecQualityScore",
    "SPEC_QUALITY_ATTRIBUTES",
    "SpecStructureCheck",
    "STRUCTURE_STATUSES",
    "PromptTemplate",
    "PROMPT_SCOPES",
    "DocumentCategory",
    "BUILTIN_CATEGORIES",
    "TypeSetMembership",
    "Skill",
    "render_skill_md",
    "AgentDefinition",
    "NODE_TYPES",
    "AGENT_RUNTIMES",
    "BUILTIN_AGENTS",
    "Invitation",
    "INVITATION_STATUSES",
    "TechStackProfile",
    "RepositoryGitHubLink",
    "CodeChunk",
    "WorkspaceGitHubConfig",
    "WorkspaceGitHubInstall",
    "WorkspaceGitHubOAuth",
    "WorkspaceLinearConnection",
    "IssueSyncLink",
    "ProjectSyncMapping",
    "SYNC_PROVIDERS",
    "SYNC_ENTITY_TYPES",
    "SYNC_ORIGINS",
    "SYNC_DIRECTIONS",
    "MAPPING_DIRECTIONS",
    "AUTO_CLOSE_POLICIES",
    "TransitionGate",
    "Team",
    "TeamMember",
    "AgentRun",
    "AgentTraceEvent",
    "RunBead",
    "AgentEventAnnotation",
    "RUN_STATUSES",
    "EVENT_TYPES",
    "Migration",
    "MIGRATION_STAGES",
    "MIGRATION_STATUSES",
    "MIGRATION_PHASES",
    "CIRun",
    "TestCase",
    "TestResult",
    "compute_test_identifier",
    "CI_STAGES",
    "CI_RUN_SCOPES",
    "CI_RUN_STATUSES",
    "TEST_RESULT_STATUSES",
    "TestCaseSpec",
    "TEST_CASE_SPEC_STATUSES",
    "TEST_CASE_SPEC_CATEGORIES",
    "SupportCustomer",
    "SupportCustomerMember",
    "SupportTicket",
    "SupportConnector",
    "SupportNotification",
    "SUPPORT_CHANNELS",
    "SUPPORT_TICKET_STATUSES",
    "SUPPORT_CLASSIFICATIONS",
    "SUPPORT_CONNECTOR_STATUSES",
    "SUPPORT_NOTIFICATION_STATUSES",
    "SUPPORT_ACK_TEMPLATES",
    "SupportCustomFieldDef",
    "SUPPORT_FIELD_TYPES",
    "TicketAnalysis",
    "TICKET_CATEGORIES",
    "SEVERITIES",
    "BLAST_RADII",
    "CUSTOMER_TIERS",
    "PRIORITIES",
    "ROUTING_DESTINATIONS",
]

# Rounds (docs/agent-loop-plan.md, step 2): what happened in which round is tagged on insert.
from .round import register_round_tagging as _register_round_tagging  # noqa: E402
from .issue import Comment as _Comment  # noqa: E402
from .linked_pr import LinkedPullRequest as _LinkedPullRequest  # noqa: E402
from .linked_commit import LinkedCommit as _LinkedCommit  # noqa: E402
from .issue_file import WorkInput as _WorkInput  # noqa: E402
from .issue_plan import IssuePlanStep as _IssuePlanStep  # noqa: E402
_register_round_tagging(_Comment, _LinkedPullRequest, _LinkedCommit, _WorkInput, _IssuePlanStep)
