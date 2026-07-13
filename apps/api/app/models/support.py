"""Customer-support intake models — tickets created from channel connectors.

A :class:`SupportTicket` is one normalized issue ingested from a channel (Slack /
Gmail / Teams) after the intake classifier decides it's a support request. This is
the table the dedup service will later operate on (embeddings + similarity added in
a follow-up migration). Kept deliberately separate from the gpm ``Issue`` model —
this is the customer-support product's own record.

Idempotency: one ticket per ``(channel, source_message_id)`` so webhook
redelivery (every channel does it) never creates duplicates.
"""

from sqlalchemy import (
    Column,
    String,
    Text,
    Boolean,
    Integer,
    DateTime,
    ForeignKey,
    UniqueConstraint,
    Index,
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.sql import func, text
from sqlalchemy.orm import relationship
from pgvector.sqlalchemy import Vector
import uuid

from ..core.database import Base

# OpenAI text-embedding-3-small dimensionality (matches DEDUP_EMBEDDING_MODEL).
EMBEDDING_DIM = 1536

SUPPORT_CHANNELS = ("slack", "gmail", "teams", "manual")
SUPPORT_TICKET_STATUSES = ("open", "pending", "resolved", "closed")
# What the intake classifier decided about an inbound message.
SUPPORT_CLASSIFICATIONS = ("issue", "not_issue", "low_confidence")
# Connector lifecycle status (surfaced in the settings UI).
SUPPORT_CONNECTOR_STATUSES = ("not_configured", "connected", "error")
# Outbound notification lifecycle (send-ledger).
SUPPORT_NOTIFICATION_STATUSES = ("pending", "sent", "failed", "skipped")
# Ack templates (PRD appendix A): A1 new, A2 same-customer dup, A3 cross-customer link, A4 review.
SUPPORT_ACK_TEMPLATES = ("A1", "A2", "A3", "A4")
# Per-customer custom-field types (catalog-defined; values live in ticket.custom_fields).
SUPPORT_FIELD_TYPES = ("text", "number", "select", "date", "bool")


class SupportCustomer(Base):
    """A client account/company a ticket can be attributed to. Distinct from a
    workspace MEMBER (a staff login user with an RBAC role): this is the external
    client whose tickets are tracked and whose KB is isolated. Scoped to a
    workspace so each operating tenant manages its own client accounts."""

    __tablename__ = "support_customers"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    workspace_id = Column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    name = Column(String(255), nullable=False)
    external_ref = Column(String(255), nullable=True, index=True)  # CRM id / domain / etc.
    # Drives triage impact/priority (enterprise|business|standard|free). NULL ⇒ standard.
    tier = Column(String(16), nullable=True)
    # Channel acks: post a confirmation back into the client's channel on intake.
    acks_enabled = Column(Boolean, nullable=False, default=True, server_default="true")
    # Optional per-customer overrides of the A1–A4 ack templates ({"A1": "...", ...}).
    ack_templates = Column(JSONB, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    def __repr__(self) -> str:
        return f"<SupportCustomer(id={self.id}, name={self.name})>"


class SupportCustomerMember(Base):
    """Links a login user to a client account. A user with ≥1 membership is a CLIENT
    (portal-scoped to those accounts' tickets); a user with none is STAFF (the
    centralized team console — sees all tickets). Staff invite/link clients."""

    __tablename__ = "support_customer_members"

    customer_id = Column(
        UUID(as_uuid=True),
        ForeignKey("support_customers.id", ondelete="CASCADE"),
        primary_key=True,
    )
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        Index("ix_support_customer_members_user_id", "user_id"),
    )

    customer = relationship("SupportCustomer", backref="members")
    user = relationship("User")

    def __repr__(self) -> str:
        return f"<SupportCustomerMember(customer={self.customer_id}, user={self.user_id})>"


class SupportTicket(Base):
    """A support issue ingested from a channel connector."""

    __tablename__ = "support_tickets"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)

    customer_id = Column(
        UUID(as_uuid=True),
        ForeignKey("support_customers.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    channel = Column(String(16), nullable=False)             # one of SUPPORT_CHANNELS
    source_message_id = Column(String(255), nullable=False)  # provider message id (idempotency)

    reporter_external_id = Column(String(255), nullable=True)  # slack user id / email
    reporter_display = Column(String(255), nullable=True)

    subject = Column(String(500), nullable=True)
    body_normalized = Column(Text, nullable=False)
    raw_meta = Column(JSONB, nullable=True)  # thread refs, channel id, headers, etc.

    # Per-customer custom attribute VALUES, keyed by support_custom_field_def.key.
    # The catalog (defs) defines what's allowed; writes are validated against it.
    custom_fields = Column(JSONB, nullable=True)

    status = Column(String(16), nullable=False, default="open", server_default="open")
    classification = Column(String(16), nullable=True)  # one of SUPPORT_CLASSIFICATIONS

    # Dedup (FR-2.x): the body embedding + provenance. content_hash lets us skip
    # re-embedding unchanged text; embedding_model lets us bulk re-embed on a model
    # change. NULL embedding = not yet embedded (dedup fails open).
    embedding = Column(Vector(EMBEDDING_DIM), nullable=True)
    embedding_model = Column(String(64), nullable=True)
    content_hash = Column(String(64), nullable=True)
    # Dedup verdict recorded for audit/reversibility (FR-2.6): the matched ticket +
    # confidence + decision (new|same_customer_dup|cross_customer_link|review).
    dedup_decision = Column(String(32), nullable=True)
    dedup_matched_ticket_id = Column(
        UUID(as_uuid=True),
        ForeignKey("support_tickets.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Hybrid model: a confirmed ticket is PROMOTED to a gpm Issue(type='ticket') for
    # tracked work. This links back to that issue (NULL = not yet promoted).
    promoted_issue_id = Column(
        UUID(as_uuid=True),
        ForeignKey("issues.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # For future cross-customer linking / dedup (FR-2.4) — the shared parent.
    parent_ticket_id = Column(
        UUID(as_uuid=True),
        ForeignKey("support_tickets.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    # Relationships
    customer = relationship("SupportCustomer", backref="tickets")
    parent = relationship(
        "SupportTicket", remote_side=[id], foreign_keys=[parent_ticket_id],
        backref="linked_reports",
    )
    promoted_issue = relationship("Issue", backref="source_support_tickets")

    __table_args__ = (
        # Webhook redelivery safety: one ticket per (channel, source message).
        UniqueConstraint("channel", "source_message_id", name="uq_support_tickets_channel_msg"),
        Index("ix_support_tickets_status", "status"),
        Index("ix_support_tickets_created_at", "created_at"),
        # GIN index for filtering tickets by custom field values (custom_fields @> '{...}').
        Index("ix_support_tickets_custom_fields", "custom_fields", postgresql_using="gin"),
        # The HNSW cosine index on `embedding` (ix_support_tickets_embedding_hnsw) is created
        # via raw SQL in migration 0007 — its `vector_cosine_ops` opclass can't round-trip
        # through autogenerate, so it's excluded from `alembic check` in env.py instead.
    )

    def __repr__(self) -> str:
        return f"<SupportTicket(id={self.id}, channel={self.channel}, status={self.status})>"


class SupportCustomFieldDef(Base):
    """Per-customer custom-field catalog. Defines what attributes a customer's tickets
    may carry; the values live in SupportTicket.custom_fields (JSONB), validated
    against these defs. Avoids per-customer columns / schema churn."""

    __tablename__ = "support_custom_field_def"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    customer_id = Column(
        UUID(as_uuid=True),
        ForeignKey("support_customers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    key = Column(String(64), nullable=False)            # JSON key in ticket.custom_fields
    label = Column(String(255), nullable=False)
    field_type = Column(String(16), nullable=False, default="text", server_default="text")  # SUPPORT_FIELD_TYPES
    options = Column(JSONB, nullable=True)              # for type=select: ["a","b",...]
    required = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    position = Column(Integer, nullable=False, default=0, server_default="0")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False,
    )

    customer = relationship("SupportCustomer", backref="custom_field_defs")

    __table_args__ = (
        UniqueConstraint("customer_id", "key", name="uq_support_custom_field_customer_key"),
    )

    def __repr__(self) -> str:
        return f"<SupportCustomFieldDef(customer={self.customer_id}, key={self.key}, type={self.field_type})>"


class SupportConnector(Base):
    """A per-customer channel connector, configured from the Settings UI.

    Inbound webhooks route to the right customer via ``webhook_token`` in the URL
    (each customer pastes their own URL into Slack/Google), and are verified with
    that connector's own secret. Secrets are Fernet-encrypted at rest
    (see core/crypto.py), mirroring workspace.s3_secret_access_key_enc.
    """

    __tablename__ = "support_connectors"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    customer_id = Column(
        UUID(as_uuid=True),
        ForeignKey("support_customers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    channel = Column(String(16), nullable=False)             # one of SUPPORT_CHANNELS
    enabled = Column(Boolean, nullable=False, default=False, server_default=text("false"))

    # Opaque token embedded in the inbound webhook URL → routes to this connector/customer.
    webhook_token = Column(String(64), nullable=False, unique=True, index=True)

    # Encrypted secrets (NULL = unset). Never returned to the client in plaintext.
    signing_secret_enc = Column(Text, nullable=True)   # Slack signing secret
    bot_token_enc = Column(Text, nullable=True)        # Slack bot token (post acks)
    oauth_token_enc = Column(Text, nullable=True)      # Gmail/Teams OAuth (future)

    routing_ref = Column(String(255), nullable=True)   # slack team_id / gmail address (reference)
    config = Column(JSONB, nullable=True)              # {support_channels:[], keywords:[], trigger:""}

    status = Column(String(32), nullable=False, default="not_configured", server_default="not_configured")
    last_verified_at = Column(DateTime(timezone=True), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    customer = relationship("SupportCustomer", backref="connectors")

    __table_args__ = (
        # One connector per channel per customer.
        UniqueConstraint("customer_id", "channel", name="uq_support_connectors_customer_channel"),
    )

    def __repr__(self) -> str:
        return f"<SupportConnector(customer={self.customer_id}, channel={self.channel}, enabled={self.enabled})>"


class SupportNotification(Base):
    """Outbound notification send-ledger (FR-5). One row per intended send; the unique
    ``dedup_key`` makes the whole intake→dedup→notify chain safe against retries and
    webhook redelivery (never double-send to a customer)."""

    __tablename__ = "support_notifications"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    ticket_id = Column(
        UUID(as_uuid=True),
        ForeignKey("support_tickets.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    customer_id = Column(UUID(as_uuid=True), nullable=True, index=True)

    channel = Column(String(16), nullable=False)        # slack | email
    recipient = Column(String(255), nullable=True)      # slack channel id / email address
    template = Column(String(8), nullable=True)         # one of SUPPORT_ACK_TEMPLATES

    # Idempotency: e.g. "ack:<ticket_id>" → exactly one ack per ticket.
    dedup_key = Column(String(255), nullable=False, unique=True, index=True)

    subject = Column(String(500), nullable=True)        # email
    body = Column(Text, nullable=False)
    status = Column(String(16), nullable=False, default="pending", server_default="pending")  # SUPPORT_NOTIFICATION_STATUSES
    error = Column(Text, nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    sent_at = Column(DateTime(timezone=True), nullable=True)

    # `dedup_key` already carries unique=True + index=True (→ a unique index); the migration
    # ALSO created this separately-named unique constraint. Declare it so the model matches.
    __table_args__ = (
        UniqueConstraint("dedup_key", name="uq_support_notifications_dedup_key"),
    )

    ticket = relationship("SupportTicket", backref="notifications")

    def __repr__(self) -> str:
        return f"<SupportNotification(id={self.id}, channel={self.channel}, status={self.status})>"


class WorkspaceSlackConfig(Base):
    """Per-workspace Slack app credentials (configurable in Settings; encrypted).

    Each workspace can run its own Slack app — its client_id/secret drive the OAuth
    install, and its signing secret verifies that app's inbound Events. Any field left
    blank falls back to the platform env (SLACK_CLIENT_ID / _SECRET / _SIGNING_SECRET)."""

    __tablename__ = "workspace_slack_config"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    # Uniqueness comes from the named constraint in __table_args__ (matching the migration,
    # which pairs it with a plain non-unique index); the column itself just carries index=True.
    workspace_id = Column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    client_id = Column(String(64), nullable=True)
    client_secret_enc = Column(Text, nullable=True)     # Fernet-encrypted
    signing_secret_enc = Column(Text, nullable=True)    # Fernet-encrypted
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(),
                        onupdate=func.now(), nullable=False)

    __table_args__ = (
        UniqueConstraint("workspace_id", name="uq_workspace_slack_config_workspace"),
    )

    workspace = relationship("Workspace", backref="slack_config")

    def __repr__(self) -> str:
        return f"<WorkspaceSlackConfig(workspace={self.workspace_id})>"


class WorkspaceSlackInstall(Base):
    """A Slack app install for a workspace (one platform app, "Add to Slack").

    The workspace owner authorizes OUR Slack app into their Slack workspace; we keep
    the per-workspace bot token (encrypted) and identify inbound events by ``team_id``.
    Per-client channel mapping lives on SupportConnector (channel='slack',
    routing_ref=<slack channel id>). One install per workspace AND per Slack team."""

    __tablename__ = "workspace_slack_installs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    # Uniqueness on workspace_id and team_id comes from the named constraints in
    # __table_args__ (matching the migration, which pairs each with a plain non-unique index).
    workspace_id = Column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    team_id = Column(String(32), nullable=False, index=True)   # Slack team/workspace id
    team_name = Column(String(255), nullable=True)
    bot_user_id = Column(String(32), nullable=True)
    bot_token_enc = Column(Text, nullable=False)        # xoxb-… (Fernet-encrypted)
    authed_user_id = Column(String(32), nullable=True)  # the installing Slack user
    scope = Column(Text, nullable=True)                 # granted scopes (comma-sep from Slack)
    installed_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    raw = Column(JSONB, nullable=True)                  # full oauth.v2.access response (minus secrets)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(),
                        onupdate=func.now(), nullable=False)

    __table_args__ = (
        UniqueConstraint("workspace_id", name="uq_workspace_slack_installs_workspace"),
        UniqueConstraint("team_id", name="uq_workspace_slack_installs_team"),
    )

    workspace = relationship("Workspace", backref="slack_install")
    installed_by = relationship("User")

    def __repr__(self) -> str:
        return f"<WorkspaceSlackInstall(workspace={self.workspace_id}, team={self.team_id})>"
