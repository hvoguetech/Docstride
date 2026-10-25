"""Agent definitions — the Agents control-plane registry (spec 6162984c, M1).

A durable, workspace-scoped **binding** that makes a pipeline agent a first-class,
configurable unit. It binds the primitives that already exist — an editable prompt (by
``prompt_registry`` key), a set of workspace skills, a model, and a tool policy (the ros MCP
allow-list) — **without duplicating any of that content**. The effective config is composed
at read time (see ``services/agent_registry``).

Built-in defaults live in CODE (``BUILTIN_AGENTS``), mirroring ``prompt_registry.DEFAULTS`` and
``document_category.BUILTIN_CATEGORIES``. This table stores only per-workspace *overrides* of a
built-in (keyed by ``key``) and future *custom* agents. So a built-in can be customized (an
override row) but never deleted — deleting the row just reverts to the code default. The catalog
= built-ins merged with the workspace's rows.

Accountability: this is a *configuration* surface only. It cannot grant an agent the ability to
approve, advance readiness, mark an AC met, waive, materialize claimable work, or ship — those
stay human-only regardless of any binding. Create/update/delete/enable are human-only at the API.
"""

from sqlalchemy import Column, String, Text, Boolean, DateTime, ForeignKey, JSON, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func, text
from sqlalchemy.orm import relationship
import uuid

from ..core.database import Base

# Pipeline node roles (spec 6162984c). ``custom`` = a user-authored, non-pipeline agent.
NODE_TYPES = ("spec_writer", "reviewer", "architecture_planner", "test_case_planner", "custom")
# Where an agent executes. ``spec_agent`` = today's in-process conversational runtime;
# ``spec_planner`` = the streamed spec→epic+stories planner (services/run_engine); ``agent_task``
# = the general "agent + instruction → output" runtime (services/agent_task_engine, atlas #536) —
# the doc-less node for general agentic pipelines; ``langgraph`` = the LangGraph + Claude Code SDK
# worker (design 31888b75). Migrated node-by-node.
AGENT_RUNTIMES = ("spec_agent", "spec_planner", "agent_task", "langgraph")

# Built-in spec-pipeline agents, seeded from code. ``prompt_key`` points at an existing
# prompt_registry key (or None where a node supplies its own prompt); ``tool_policy`` is a
# starter ros MCP allow-list per role (a subset that keeps writes MCP-only + gate-respecting).
BUILTIN_AGENTS: dict[str, dict] = {
    "chat_intent_router": {
        "display_name": "Chat intent router",
        "description": "Classifies each Builder-chat message (create/edit a spec, search, make a file, "
                       "or just chat) so the right action runs. Edit its prompt to tune how it routes.",
        "node_type": "custom",
        "prompt_key": "chat.intent_router",
        "tool_policy": [],
    },
    "spec_writer": {
        "display_name": "Spec Writer",
        "description": "Drafts spec sections + acceptance criteria (draft / not_met) from a brief and repo context.",
        "node_type": "spec_writer",
        "prompt_key": "spec.agent",
        "tool_policy": [
            "get_document", "search_code", "create_spec_section",
            "create_acceptance_criterion", "extract_spec_sections_from_body",
        ],
        "runtime": "spec_agent",
    },
    "reviewer": {
        "display_name": "Spec Reviewer (tech-readiness)",
        "description": "Advisory quality + structure + tech-readiness grounding over the spec and linked code.",
        "node_type": "reviewer",
        "prompt_key": "spec.structure",
        "tool_policy": ["get_document", "search_code", "add_document_reference"],
        "runtime": "spec_agent",
    },
    "architecture_planner": {
        "display_name": "Architecture Planner",
        "description": "Cross-repo, code-grounded plan proposal; each task cites the ACs it covers + a target repo.",
        "node_type": "architecture_planner",
        "prompt_key": None,
        "tool_policy": ["get_document", "search_code", "create_task", "add_dependency", "create_release",
                        "set_parent", "link_document_to_issue"],
        "runtime": "spec_agent",
    },
    "test_case_planner": {
        "display_name": "Test Case Planner",
        "description": "Proposes test-case specs bound to acceptance criteria (status proposed).",
        "node_type": "test_case_planner",
        "prompt_key": "spec.extraction",
        "tool_policy": ["get_document", "create_acceptance_criterion"],
        "runtime": "spec_agent",
    },
    "approvals_agent": {
        "display_name": "Approvals Agent",
        "description": "Drives document-approval workflows (atlas #680): polls awaiting-agent runs, "
                       "reasons over each stage's criteria + the document, and advances / asks / "
                       "rejects. Owns the Slack round-trip for questions. Cannot do the final "
                       "approval — that stays human. Mint one shared key for it per workspace.",
        "node_type": "custom",
        "prompt_key": None,
        # Exactly the agent-driven approval tools (ros_tools) — confined by AGENT_TOOL_ENFORCEMENT to
        # its workspace + these tools. It can read a doc to reason, but not write specs/issues.
        "tool_policy": [
            "get_document", "list_approval_runs", "get_approval_run",
            "advance_approval_run", "ask_approval_question", "answer_approval_question",
            "reject_approval_run",
        ],
    },
}


class AgentDefinition(Base):
    """One agent's binding at a workspace (override of a built-in, or a custom agent)."""

    __tablename__ = "agent_definitions"

    __table_args__ = (
        UniqueConstraint("workspace_id", "key", name="uq_agent_def_workspace_key"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    workspace_id = Column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    key = Column(String(80), nullable=False)                 # stable slug, e.g. spec_writer
    display_name = Column(String(160), nullable=False)
    description = Column(Text, nullable=False, default="", server_default="")
    node_type = Column(String(40), nullable=False, default="custom", server_default="custom")  # NODE_TYPES
    # Assigned agent role (agent_role.BUILTIN_ROLES / agent_roles). The agent INHERITS this role's
    # capabilities as its effective tool_policy; null or 'custom' → use this row's own tool_policy.
    role_key = Column(String(80), nullable=True)
    # Editable system prompt resolves from this prompt_registry key (per-repo/workspace override
    # chain); null = the node supplies its own prompt. No prompt content is stored here.
    prompt_key = Column(String(80), nullable=True)
    skill_slugs = Column(JSON, nullable=False, default=list, server_default="[]")   # list[str]
    model = Column(String(100), nullable=True)               # explicit model id, or null → inherit workspace_llm_config
    tool_policy = Column(JSON, nullable=False, default=list, server_default="[]")   # list[str] ros MCP tool names
    enabled = Column(Boolean, nullable=False, default=True, server_default=text("true"))
    is_builtin = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    runtime = Column(String(20), nullable=False, default="spec_agent", server_default="spec_agent")  # AGENT_RUNTIMES
    created_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False,
    )

    workspace = relationship("Workspace")
    created_by = relationship("User")

    def __repr__(self) -> str:
        return f"<AgentDefinition(key={self.key}, workspace_id={self.workspace_id}, runtime={self.runtime})>"
