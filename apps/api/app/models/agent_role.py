"""Agent roles — a governed capability catalog for agents (spec 6162984c follow-on).

An *agent role* bundles a set of ros MCP capabilities (tool names) under a named, reusable role
(e.g. Developer, Program Manager, Spec Writer). An agent is assigned a role and INHERITS its
capabilities — change the role once and every agent on it updates ("define once, reuse"), exactly
like the workspace Roles tab governs member permissions, but at ros-tool granularity.

Built-in role defaults live in code (``BUILTIN_ROLES``); this table stores only per-workspace
overrides of a built-in and workspace-authored custom roles (a row with a built-in's key overrides
that built-in). The ``custom`` role is the freeform escape hatch: an agent on ``custom`` sets its
own tool_policy directly rather than inheriting a role.

Accountability: capability sets are ros-tool allow-lists only. Human-only actions — close /
approve / waive / release / force-unlock — are NEVER capabilities and never appear here; run-time
writes still pass through the ros MCP's human gates whatever a role grants.
"""

from __future__ import annotations

import uuid

from sqlalchemy import Column, String, Text, Boolean, DateTime, ForeignKey, JSON, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID

from ..core.database import Base

# The freeform role: an agent on this role carries its OWN tool_policy (no inheritance).
CUSTOM_ROLE_KEY = "custom"

# Built-in roles, seeded from code. `capabilities` is a starter ros MCP allow-list per role
# (gate-respecting reads + draft-writes). `pipeline` marks the four spec-pipeline node roles
# (their keys match agent_definition.NODE_TYPES). Keep human-only actions out of every set.
BUILTIN_ROLES: dict[str, dict] = {
    "spec_writer": {
        "label": "Spec Writer",
        "description": "Drafts spec sections + acceptance criteria from a brief and repo context.",
        "pipeline": True,
        "capabilities": [
            "get_document", "list_document_revisions", "diff_document_revisions", "search_code", "assemble_context", "get_prior_directions",
            "create_spec_section", "update_section_status", "create_acceptance_criterion",
            "delete_acceptance_criterion", "extract_spec_sections_from_body", "add_document_reference",
            "update_spec_section", "delete_spec_section", "update_acceptance_criterion_text",
            "list_document_comments", "add_document_comment", "resolve_document_comment",
        ],
    },
    "reviewer": {
        "label": "Reviewer",
        "description": "Advisory quality + structure + tech-readiness review over the spec and linked code.",
        "pipeline": True,
        "capabilities": [
            "get_document", "list_document_revisions", "diff_document_revisions", "get_issue", "get_issue_context", "get_plan", "get_feedback", "list_questions", "list_issue_files", "read_issue_file", "get_issue_team", "get_issue_next", "search_code", "assemble_context",
            "get_prior_directions", "add_document_reference", "add_comment",
            "list_document_comments", "add_document_comment",
        ],
    },
    "architecture_planner": {
        "label": "Architecture Planner",
        "description": "Code-grounded plan proposal; decomposes a spec into tasks with dependencies.",
        "pipeline": True,
        "capabilities": [
            "get_document", "list_document_revisions", "diff_document_revisions", "get_issue", "get_issue_context", "get_plan", "get_feedback", "list_questions", "list_issue_files", "read_issue_file", "get_issue_team", "get_issue_next", "get_issue_links", "list_issues",
            "find_similar_issues", "search_code", "assemble_context", "get_prior_directions",
            "create_task", "add_dependency", "set_parent", "link_issues", "create_release",
            "link_document_to_issue",
            "list_document_comments",
        ],
    },
    "test_case_planner": {
        "label": "Test Case Planner",
        "description": "Proposes test-case specs bound to acceptance criteria.",
        "pipeline": True,
        "capabilities": [
            "get_document", "list_document_revisions", "diff_document_revisions", "get_issue_context", "get_plan", "get_feedback", "list_questions", "list_issue_files", "read_issue_file", "get_issue_team", "get_issue_next", "search_code", "assemble_context",
            "get_prior_directions", "create_acceptance_criterion", "update_acceptance_criterion",
            "list_document_comments",
        ],
    },
    "developer": {
        "label": "Developer",
        "description": "Implements issues: claims work, reads context, records progress + AC evidence, links commits/PRs, marks dev done. Cannot close issues — that is a human/PM action.",
        "pipeline": False,
        "capabilities": [
            "get_document", "list_document_revisions", "diff_document_revisions", "get_issue", "get_issue_context", "get_plan", "get_feedback", "list_questions", "list_issue_files", "read_issue_file", "get_issue_team", "get_issue_next", "get_issue_links", "list_issues",
            "list_ready_work", "find_similar_issues", "search_code", "assemble_context",
            "get_prior_directions", "claim_issue", "release_claim", "list_my_claims", "update_section_status",
            "set_plan", "update_plan_step", "post_progress", "mark_feedback_addressed", "address_feedback", "ask_question",
            "answer_question",
            "create_subtasks",
            "update_acceptance_criterion", "link_commit", "link_pull_request", "add_comment",
            "save_carryover", "report_blocker", "mark_dev_done", "hand_off", "claim_handoff",
            "record_check", "list_checks", "record_artifact", "list_artifacts", "read_artifact",
            "link_document_to_issue", "create_note", "attach_artifact", "check_issue_transition",
            "list_document_comments",
        ],
    },
    "program_manager": {
        "label": "Program Manager",
        "description": "Plans and coordinates: creates/links issues + releases, proposes plans, updates fields, comments. Still cannot close/approve — humans release.",
        "pipeline": False,
        "capabilities": [
            "get_document", "list_document_revisions", "diff_document_revisions", "get_issue", "get_issue_context", "get_plan", "get_feedback", "list_questions", "list_issue_files", "read_issue_file", "get_issue_team", "get_issue_next", "get_issue_links", "list_issues",
            "list_ready_work", "find_similar_issues", "assemble_context", "get_prior_directions",
            "create_task", "add_dependency", "set_parent", "link_issues", "create_release",
            "attach_issue_to_release", "update_issue", "add_comment", "report_blocker", "release_claim",
            "set_plan", "update_plan_step", "post_progress", "mark_feedback_addressed", "address_feedback", "ask_question",
            "answer_question", "add_feedback",
            "create_subtasks",
            "create_proposal", "promote_direction", "save_carryover",
            "create_milestone", "link_document_to_issue", "set_primary_spec", "unlink_document_from_issue",
            "request_document_review", "create_note", "promote_note", "attach_artifact",
            "check_issue_transition", "set_version_label", "set_document_stage",
            "list_document_comments",
        ],
    },
    "doc_author": {
        "label": "Doc Author",
        "description": "Writes and maintains documents end to end: creates and revises documents (incl. diagram, "
                       "data-model, mockup and drawing blocks), structures specs into sections + acceptance "
                       "criteria, files them, links them to issues at a version, and requests review. Cannot "
                       "approve a spec or waive criteria — humans release.",
        "pipeline": False,
        "capabilities": [
            "get_document", "list_document_revisions", "diff_document_revisions", "get_issue", "get_issue_context", "get_plan", "get_feedback", "list_questions", "list_issue_files", "read_issue_file", "get_issue_team", "get_issue_next", "list_issues", "search_code",
            "assemble_context", "get_prior_directions", "query_project_data", "graph_ask",
            "create_document", "update_document", "move_document", "create_folder",
            "add_document_reference", "remove_document_reference",
            "create_spec_section", "create_acceptance_criterion", "delete_acceptance_criterion",
            "update_spec_section", "delete_spec_section", "update_acceptance_criterion_text",
            "extract_spec_sections_from_body", "request_document_review",
            "publish_document_draft", "discard_document_draft", "submit_spec_for_review", "resume_spec_editing",
            "link_document_to_issue", "set_primary_spec", "unlink_document_from_issue",
            "add_comment", "create_note", "set_version_label", "set_document_stage",
            "post_progress", "ask_question", "answer_question",
            "list_document_comments", "add_document_comment", "resolve_document_comment",
        ],
    },
    # Agent loop (docs/agent-loop-plan.md): the owners of build and test phases. Narrow on purpose —
    # reads, progress, questions, taking and passing on a hand-off, and the one output each produces.
    # Step 3 adds record_check / list_checks; step 4 record_artifact / list_artifacts / read_artifact.
    # Step 5: address_feedback (both); the tester (and the program manager) also give feedback (add_feedback).
    "builder": {
        "label": "Builder",
        "description": "Builds what a phase asks for (an APK, an image, a preview) from a commit and attaches it to "
                       "the issue with its build details. Cannot change code, specs or the issue's fields.",
        "pipeline": False,
        "capabilities": [
            "get_issue", "get_issue_context", "get_issue_next", "get_plan", "get_feedback", "list_questions",
            "list_issue_files", "read_issue_file", "get_issue_team", "search_code", "assemble_context",
            "claim_issue", "claim_handoff", "hand_off", "release_claim", "list_my_claims", "post_progress",
            "ask_question", "answer_question", "add_comment", "report_blocker", "attach_artifact", "link_commit",
            "list_checks", "record_artifact", "list_artifacts", "read_artifact", "address_feedback",
        ],
    },
    "tester": {
        "label": "Tester",
        "description": "Tests a build or a commit (device tests, end-to-end, manual QA) and records the result against "
                       "the acceptance criteria. Cannot change code, close issues or waive criteria.",
        "pipeline": False,
        "capabilities": [
            "get_issue", "get_issue_context", "get_issue_next", "get_plan", "get_feedback", "list_questions",
            "list_issue_files", "read_issue_file", "get_issue_team", "get_document", "search_code",
            "assemble_context", "claim_issue", "claim_handoff", "hand_off", "release_claim", "list_my_claims",
            "post_progress", "ask_question", "answer_question", "add_comment", "report_blocker",
            "update_acceptance_criterion", "record_check", "list_checks", "attach_artifact", "record_artifact",
            "list_artifacts", "read_artifact", "add_feedback", "address_feedback",
        ],
    },
    CUSTOM_ROLE_KEY: {
        "label": "Custom",
        "description": "Freeform — this agent sets its own capabilities directly instead of inheriting a role.",
        "pipeline": False,
        "capabilities": [],
    },
}


class AgentRole(Base):
    """One workspace's override of a built-in role, or a workspace-authored custom role."""

    __tablename__ = "agent_roles"
    __table_args__ = (
        UniqueConstraint("workspace_id", "key", name="uq_agent_role_workspace_key"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    workspace_id = Column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    key = Column(String(80), nullable=False)                 # stable slug, e.g. program_manager
    label = Column(String(160), nullable=False)
    description = Column(Text, nullable=False, default="", server_default="")
    capabilities = Column(JSON, nullable=False, default=list, server_default="[]")  # list[str] ros tool names
    is_builtin = Column(Boolean, nullable=False, default=False, server_default="false")
    created_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
