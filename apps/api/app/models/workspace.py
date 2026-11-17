"""Workspace model for multi-repo organization."""

from sqlalchemy import Column, String, DateTime, Text, ForeignKey, Boolean, Numeric, Integer
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
import uuid

from ..core.database import Base


class Workspace(Base):
    """Workspace model for grouping repositories."""

    __tablename__ = "workspaces"

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True
    )
    name = Column(
        String(100),
        nullable=False,
        unique=True
    )
    slug = Column(
        String(100),
        nullable=False,
        unique=True,
        index=True
    )
    domain = Column(
        String(255),
        nullable=True,
        unique=True,
        index=True  # the email domain that owns this workspace (one tenant = one workspace)
    )
    description = Column(
        Text,
        nullable=True
    )
    owner_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=False,
        index=True
    )
    slack_webhook_url = Column(String(500), nullable=True)
    slack_channel = Column(String(100), nullable=True)
    notifications_enabled = Column(Boolean, default=True, nullable=False, server_default="true")
    # Agent document edits land as drafts that only a person may publish (agent-readiness M2.2).
    agent_edits_as_drafts = Column(Boolean, default=False, nullable=False, server_default="false")
    # Rounds (docs/agent-loop-plan.md, step 3): after this many rounds a failed check waits for the
    # accountable person before the next round starts. NULL → 3; 0 → never ask.
    round_check_in_after = Column(Integer, nullable=True)
    agent_webhook_url = Column(String(500), nullable=True)  # URL to notify agents of new work
    agent_webhook_secret = Column(String(200), nullable=True)  # shared secret for HMAC signing

    # CI/CD quality-gate default for the workspace's repos (c6g.2, plan §7.3).
    # A repo's own ci_gate_mode overrides this; NULL here ⇒ fall back to 'annotate'.
    ci_gate_mode = Column(String(16), nullable=True)  # one of CI_GATE_MODES

    # Default document parser for uploaded docs (atlas #652): 'docling' (deterministic layout+tables,
    # the default) or 'ai' (LLM/Claude document parse — handles scanned/complex PDFs + OCR, costs a
    # per-doc LLM call). A per-doc Re-parse can override this. NULL ⇒ DOC_PARSER_DEFAULT.
    doc_parser = Column(String(16), nullable=True)  # one of DOC_PARSERS

    # Workspace business/company context (atlas #656): {website, summary} — grounds glossary
    # seeding. Human-owned: the summary is agent-drafted
    # from the website but a person edits + saves it. NULL ⇒ not set.
    business_profile = Column(JSONB, nullable=True)

    # Bring-your-own object storage (artifacts/files). When fully set, the workspace's repos
    # upload/download artifacts to THIS bucket instead of the central one. Secret is encrypted
    # at rest (Fernet). All NULL/blank ⇒ fall back to central storage.
    s3_endpoint_url = Column(String(500), nullable=True)
    s3_region = Column(String(100), nullable=True)
    s3_bucket = Column(String(255), nullable=True)
    s3_access_key_id = Column(String(255), nullable=True)
    s3_secret_access_key_enc = Column(Text, nullable=True)  # Fernet-encrypted secret key
    s3_use_ssl = Column(Boolean, nullable=True)

    # LLM spend gateway (atlas #490 P3): this workspace's LiteLLM Proxy virtual key
    # (Fernet-encrypted) + optional monthly USD budget (null = unlimited). The proxy meters +
    # budget-caps per virtual key, so spend attributes to the workspace and a budget → 429.
    llm_virtual_key_enc = Column(Text, nullable=True)
    llm_monthly_budget_usd = Column(Numeric(12, 2), nullable=True)

    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False
    )

    # Relationships
    owner = relationship("User", backref="owned_workspaces")

    def __repr__(self) -> str:
        return f"<Workspace(id={self.id}, name={self.name}, slug={self.slug})>"


# Document parser choice (atlas #652). 'docling' = deterministic Docling parse-svc (default);
# 'ai' = LLM/Claude document parse (scanned/complex PDFs + OCR, costs a per-doc LLM call).
DOC_PARSERS = ("docling", "ai")
DOC_PARSER_DEFAULT = "docling"


def resolve_doc_parser(workspace) -> str:
    """Effective default parser for a workspace: its ``doc_parser`` or the system default. A per-doc
    Re-parse override is applied by the caller, not here."""
    val = getattr(workspace, "doc_parser", None)
    return val if val in DOC_PARSERS else DOC_PARSER_DEFAULT
