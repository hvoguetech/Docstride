"""External-pipeline commands + their invocation queue (docs/external-pipelines-plan.md).

A ``Command`` binds an invocable slug to a minted SCOPED agent (a bound agent-user). Invoking it
enqueues a ``CommandInvocation`` that a customer-hosted crew PULLs (GET /agent/work), runs on its own
infra, and returns an outcome for (POST /agent/outcomes) — which lands as a governed proposal pending
human ratification. The crew authenticates with the agent's scoped ``gpc_`` key, so scoped-key
enforcement (services/agent_authz) confines what it may read/write while it runs.
"""

import uuid

from sqlalchemy import (
    Column, String, Text, Boolean, DateTime, ForeignKey, UniqueConstraint, Index, func, text,
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import relationship

from ..core.database import Base

INVOCATION_STATUSES = ("pending", "claimed", "done", "failed")

# Built-in capabilities that an external command may override (docs/command-overrides-increment-1.md).
# Each has a published output contract in services/capability_contract.py.
# Capabilities a workspace may route to an external command. refine/review hit a synchronous
# endpoint (drop-in override); plan is honored at BOTH the sync endpoint (propose_spec_plan) and the
# streamed planner run (SpecPlannerEngine), so the external agent's proposal streams through the run
# timeline exactly like the in-app planner.
OVERRIDABLE_CAPABILITIES = ("refine", "review", "plan", "preview")

# What a custom command's action IS (the discriminator behind command_dispatch.run_command):
#   webhook — POST a signed envelope to endpoint_url and use the response (the existing push path)
#   prompt  — run prompt_template through the workspace's configured LLM and return the text
#   queue   — enqueue for a customer crew to PULL (the existing pull path)
# Backfilled from the legacy delivery_mode on migrate (push→webhook, pull→queue); delivery_mode is
# kept in sync so the transport-level push/pull code keeps working.
ACTION_TYPES = ("webhook", "prompt", "queue")


class Command(Base):
    __tablename__ = "commands"
    __table_args__ = (UniqueConstraint("workspace_id", "slug", name="uq_commands_workspace_slug"),)

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    workspace_id = Column(UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"),
                          nullable=False, index=True)
    slug = Column(String(80), nullable=False)
    title = Column(String(200), nullable=False)
    description = Column(Text, nullable=True)
    agent_user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"),
                           nullable=True, index=True)
    input_schema = Column(JSONB, nullable=True)
    enabled = Column(Boolean, nullable=False, default=True, server_default="true")
    # Delivery: 'pull' (crew polls GET /agent/work) or 'push' (we POST a signed envelope to
    # endpoint_url on invoke). signing_secret_enc lets the crew verify the push is from us.
    delivery_mode = Column(String(10), nullable=False, default="pull", server_default="pull")
    # action_type (ACTION_TYPES) is the first-class discriminator; delivery_mode is derived from it
    # for back-compat. prompt_template holds the AI prompt for action_type='prompt'. show_in_builder
    # controls whether the command appears in the Builder chat slash-menu.
    action_type = Column(String(20), nullable=False, default="queue", server_default="queue")
    prompt_template = Column(Text, nullable=True)
    show_in_builder = Column(Boolean, nullable=False, default=True, server_default="true")
    endpoint_url = Column(String(1024), nullable=True)
    signing_secret_enc = Column(Text, nullable=True)
    # Inbound URL trigger (separate concern from the OUTBOUND signing_secret_enc above): when set, an
    # external system may fire this command via a signed URL /hooks/commands/{id}?sig=<hmac>. The sig is
    # HMAC-SHA256(trigger_secret, command_id), so the endpoint can verify the URL is genuine + bound to
    # this exact command; rotating the secret invalidates every URL ever issued for it (kill-switch).
    trigger_secret_enc = Column(Text, nullable=True)
    created_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    agent_user = relationship("User", foreign_keys=[agent_user_id])


class CommandTrigger(Base):
    """Bind an event_bus event to a command → the command auto-invokes when the event fires."""

    __tablename__ = "command_triggers"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    command_id = Column(UUID(as_uuid=True), ForeignKey("commands.id", ondelete="CASCADE"),
                        nullable=False, index=True)
    workspace_id = Column(UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"),
                          nullable=False, index=True)
    event_key = Column(String(60), nullable=False, index=True)
    filter = Column(JSONB, nullable=True)   # optional top-level key==value match on the event data
    enabled = Column(Boolean, nullable=False, default=True, server_default="true")
    created_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class CommandInvocation(Base):
    __tablename__ = "command_invocations"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    command_id = Column(UUID(as_uuid=True), ForeignKey("commands.id", ondelete="CASCADE"),
                        nullable=False, index=True)
    workspace_id = Column(UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"),
                          nullable=False, index=True)
    agent_user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"),
                           nullable=True, index=True)
    correlation_token = Column(String(64), nullable=False, unique=True, index=True)
    status = Column(String(16), nullable=False, default="pending", server_default="pending", index=True)
    payload = Column(JSONB, nullable=True)
    outcome = Column(JSONB, nullable=True)
    error = Column(Text, nullable=True)
    proposal_id = Column(UUID(as_uuid=True), nullable=True)
    invoked_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    claimed_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)

    command = relationship("Command", foreign_keys=[command_id])


class CommandBinding(Base):
    """Bind a built-in capability (e.g. 'refine') to a Command, so running that capability dispatches
    to the external workflow instead of the in-app prompt flow (docs/command-overrides-increment-1.md).

    Scope precedence: a repo-scoped binding (``repository_id`` set) overrides a workspace-default
    binding (``repository_id`` NULL) overrides the built-in. Partial unique indexes enforce one
    binding per (workspace, capability) and one per (workspace, repository, capability)."""

    __tablename__ = "command_bindings"
    __table_args__ = (
        Index("uq_command_binding_ws_cap", "workspace_id", "capability",
              unique=True, postgresql_where=text("repository_id IS NULL")),
        Index("uq_command_binding_ws_repo_cap", "workspace_id", "repository_id", "capability",
              unique=True, postgresql_where=text("repository_id IS NOT NULL")),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    workspace_id = Column(UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"),
                          nullable=False, index=True)
    # NULL = workspace-default binding; set = repo-scoped override for one project.
    repository_id = Column(UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"),
                           nullable=True, index=True)
    capability = Column(String(60), nullable=False, index=True)
    command_id = Column(UUID(as_uuid=True), ForeignKey("commands.id", ondelete="CASCADE"),
                        nullable=False, index=True)
    enabled = Column(Boolean, nullable=False, default=True, server_default="true")
    created_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    command = relationship("Command", foreign_keys=[command_id])
