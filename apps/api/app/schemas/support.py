"""Schemas for customer-support intake (connectors → normalized event → ticket)."""

from typing import Optional, Any, Dict
from datetime import datetime
from pydantic import BaseModel, Field
import uuid


class IssueEvent(BaseModel):
    """Channel-agnostic normalized inbound message (FR-1.7). Every connector emits this."""
    channel: str                                  # slack | gmail | teams
    source_message_id: str                        # provider message id (idempotency key)
    reporter_external_id: Optional[str] = None    # slack user id / email address
    reporter_display: Optional[str] = None
    subject: Optional[str] = None
    body: str                                     # normalized plain text
    raw_meta: Dict[str, Any] = Field(default_factory=dict)
    timestamp: Optional[datetime] = None


class IngestResult(BaseModel):
    """Outcome of running an IssueEvent through intake."""
    classification: str                  # issue | not_issue | low_confidence
    created: bool                        # was a new ticket created
    idempotent_replay: bool = False      # the (channel, source_message_id) already existed
    ticket_id: Optional[uuid.UUID] = None
    reason: Optional[str] = None


class SupportCustomerCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    external_ref: Optional[str] = Field(None, max_length=255)


class SupportCustomerResponse(BaseModel):
    id: uuid.UUID
    name: str
    external_ref: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True


class MeSupportCustomerResponse(BaseModel):
    """A support customer the current user can reach, flattened across every
    workspace they have support access to. Carries the workspace slug so the
    caller can build the per-customer tickets link:
    /workspaces/{workspace_slug}/support/{id}/tickets."""
    id: uuid.UUID
    name: str
    workspace_slug: str
    workspace_name: str


class ConnectorUpsert(BaseModel):
    """Create/update a connector. Secrets are write-only (never returned)."""
    channel: str = Field(..., pattern="^(slack|gmail|teams)$")
    enabled: Optional[bool] = None
    signing_secret: Optional[str] = None      # write-only
    bot_token: Optional[str] = None           # write-only
    routing_ref: Optional[str] = None
    config: Optional[Dict[str, Any]] = None   # {support_channels:[], keywords:[], trigger:""}


class ConnectorResponse(BaseModel):
    """Connector view for the UI — secrets shown only as has_* booleans."""
    id: uuid.UUID
    customer_id: uuid.UUID
    channel: str
    enabled: bool
    webhook_url: str                           # the URL to paste into Slack/Google
    has_signing_secret: bool
    has_bot_token: bool
    routing_ref: Optional[str] = None
    config: Optional[Dict[str, Any]] = None
    status: str
    last_verified_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime


class TicketTriageSummary(BaseModel):
    """Compact triage verdict for list/badge rendering (full detail via /analysis)."""
    category: Optional[str] = None
    priority: Optional[str] = None
    routing_destination: Optional[str] = None
    has_known_issue: bool = False

    class Config:
        from_attributes = True


class SupportTicketResponse(BaseModel):
    id: uuid.UUID
    customer_id: Optional[uuid.UUID] = None
    channel: str
    source_message_id: str
    reporter_external_id: Optional[str] = None
    reporter_display: Optional[str] = None
    subject: Optional[str] = None
    body_normalized: str
    status: str
    classification: Optional[str] = None
    custom_fields: Optional[Dict[str, Any]] = None
    promoted_issue_id: Optional[uuid.UUID] = None
    # Deep-link fields for the promoted issue (populated on list endpoints) so the UI
    # can link the "Promoted" badge to /{owner}/{repo}/issues/{number} after a reload.
    promoted_issue_number: Optional[int] = None
    promoted_issue_owner: Optional[str] = None
    promoted_issue_repo: Optional[str] = None
    parent_ticket_id: Optional[uuid.UUID] = None
    triage: Optional[TicketTriageSummary] = None   # populated on list endpoints
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class SupportTicketCreate(BaseModel):
    """Manually log a support ticket (staff console or client portal), channel='manual'.
    ``customer_id`` is required for staff; for a client who belongs to exactly one account
    it's inferred. ``custom_fields`` (optional) are validated against the customer catalog."""
    customer_id: Optional[uuid.UUID] = None
    subject: Optional[str] = Field(None, max_length=500)
    body: str = Field(..., min_length=1)
    reporter_display: Optional[str] = Field(None, max_length=255)
    custom_fields: Optional[Dict[str, Any]] = None


class CustomFieldDefUpsert(BaseModel):
    key: str = Field(..., pattern=r"^[a-zA-Z0-9_]+$", max_length=64)
    label: str = Field(..., min_length=1, max_length=255)
    field_type: str = Field("text", pattern="^(text|number|select|date|bool)$")
    options: Optional[list] = None        # for select
    required: bool = False
    position: int = 0


class CustomFieldDefResponse(BaseModel):
    id: uuid.UUID
    customer_id: uuid.UUID
    key: str
    label: str
    field_type: str
    options: Optional[list] = None
    required: bool
    position: int

    class Config:
        from_attributes = True


class TicketCustomFieldsUpdate(BaseModel):
    custom_fields: Dict[str, Any] = Field(default_factory=dict)


class PromoteTicketRequest(BaseModel):
    """Promote a support ticket into a tracked gpm Issue(type='ticket')."""
    owner: str = Field(..., description="repo owner username")
    repo: str = Field(..., description="repo name the issue is created in")


class PromoteTicketResponse(BaseModel):
    ticket_id: uuid.UUID
    issue_id: uuid.UUID
    issue_number: int
    repo: str
    already_promoted: bool = False


class TicketStatusUpdate(BaseModel):
    status: str = Field(..., pattern="^(open|pending|resolved|closed)$")


class CustomerMemberAdd(BaseModel):
    """Link an existing login user to a client account (staff invite)."""
    user: str = Field(..., description="username or email of the user to link")


class CustomerMemberResponse(BaseModel):
    customer_id: uuid.UUID
    user_id: uuid.UUID
    username: Optional[str] = None
    email: Optional[str] = None
    created_at: datetime
    # Set only when a brand-new login was provisioned by this call (shown once).
    created_user: bool = False
    temp_password: Optional[str] = None

    class Config:
        from_attributes = True


class KbQueryResponse(BaseModel):
    """Answer + citations from the customer's KnowledgeHub (Onyx)."""
    answer: Optional[str] = None
    citations: list = Field(default_factory=list)
    enabled: bool = True   # False when Onyx isn't configured


class KbDocumentIngest(BaseModel):
    """Push an arbitrary KB document (help article / runbook) into a customer's KnowledgeHub."""
    title: str = Field(..., min_length=1, max_length=255)
    text: str = Field(..., min_length=1)
    url: Optional[str] = Field(None, max_length=2048)
    doc_id: Optional[str] = Field(None, max_length=255, description="Stable id for upsert; auto if omitted")


class KbIngestResponse(BaseModel):
    enabled: bool
    ingested: bool = False
    doc_id: Optional[str] = None


class SlackInstallStatus(BaseModel):
    """Per-workspace Slack install state for the Settings UI."""
    configured: bool                       # platform app credentials present (env)
    connected: bool                        # this workspace has installed the bot
    team_id: Optional[str] = None
    team_name: Optional[str] = None
    bot_user_id: Optional[str] = None
    authorize_url: Optional[str] = None    # "Add to Slack" URL when not connected (or to reinstall)


class CustomerAckSettings(BaseModel):
    """Per-customer channel-ack control (toggle + optional template overrides)."""
    acks_enabled: bool = True
    ack_templates: Optional[Dict[str, Any]] = None   # {"A1": "...{ref}...{summary}...", ...}


class CustomerAckUpdate(BaseModel):
    acks_enabled: Optional[bool] = None
    ack_templates: Optional[Dict[str, Any]] = None


class SlackCredentialsUpdate(BaseModel):
    """Per-workspace Slack app credentials (write-only secrets). Blank/None keeps the
    existing value; send empty string to clear and fall back to the platform env."""
    client_id: Optional[str] = Field(None, max_length=64)
    client_secret: Optional[str] = None      # write-only
    signing_secret: Optional[str] = None     # write-only


class SlackCredentialsStatus(BaseModel):
    client_id: Optional[str] = None
    has_client_secret: bool = False
    has_signing_secret: bool = False
    using_workspace_config: bool = False     # True if any field is set on the workspace (vs env)


class SlackChannel(BaseModel):
    id: str
    name: Optional[str] = None
    is_private: bool = False
    is_member: bool = False


class SlackChannelAssign(BaseModel):
    """Map a Slack channel to a client (one channel per client)."""
    channel_id: str = Field(..., min_length=1, max_length=32)
    channel_name: Optional[str] = Field(None, max_length=255)
    enabled: bool = True


class SupportAccessResponse(BaseModel):
    """The caller's support role in a workspace — drives role-aware UI."""
    is_staff: bool
    is_client: bool
    customer_ids: list = Field(default_factory=list)


class TicketAnalysisResponse(BaseModel):
    """Triage pipeline output for a ticket."""
    ticket_id: uuid.UUID
    intent_summary: Optional[str] = None
    category: Optional[str] = None
    sentiment: Optional[str] = None
    severity: Optional[str] = None
    affected_functionality: Optional[str] = None
    blast_radius: Optional[str] = None
    understand_confidence: Optional[float] = None
    known_issue_ticket_id: Optional[uuid.UUID] = None
    kb_citations: Optional[Any] = None
    customer_tier: Optional[str] = None
    priority: Optional[str] = None
    routing_destination: Optional[str] = None
    routing_reason: Optional[str] = None
    entities: Optional[Any] = None

    class Config:
        from_attributes = True
