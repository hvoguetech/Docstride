"""Issue-file reads and "built from" snapshots (docs/agent-work-journal-plan.md, part I).

``IssueFileRead`` logs every time an agent reads an issue file version (API, MCP or download).
``WorkInput`` records, for one output (a PR, a commit or a dev-done hand-off), exactly which file
versions and spec revisions it was built from — so months later you can see what a PR used."""

import uuid

from sqlalchemy import Column, DateTime, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.sql import func

from ..core.database import Base

WORK_OUTPUT_KINDS = ("pr", "commit", "dev_done")


class IssueFileRead(Base):
    __tablename__ = "issue_file_reads"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    issue_id = Column(UUID(as_uuid=True), ForeignKey("issues.id", ondelete="CASCADE"), nullable=False)
    attachment_id = Column(UUID(as_uuid=True), ForeignKey("attachments.id", ondelete="CASCADE"), nullable=False)
    reader_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    run_id = Column(UUID(as_uuid=True), nullable=True)
    via = Column(String(16), nullable=False, default="api", server_default="api")  # api | download
    read_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class IssueFileLook(Base):
    """When a user last listed an issue's files — the "changed since last look" baseline. Separate from
    ``issue_views`` so listing files never moves the feedback / page-view cursor."""
    __tablename__ = "issue_file_looks"

    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    issue_id = Column(UUID(as_uuid=True), ForeignKey("issues.id", ondelete="CASCADE"), primary_key=True)
    seen_at = Column(DateTime(timezone=True), nullable=False)


class WorkInput(Base):
    __tablename__ = "work_inputs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    issue_id = Column(UUID(as_uuid=True), ForeignKey("issues.id", ondelete="CASCADE"), nullable=False, index=True)
    # The round this happened in (docs/agent-loop-plan.md, step 2); set on insert by services/rounds.
    round_id = Column(UUID(as_uuid=True), ForeignKey("issue_rounds.id", ondelete="SET NULL"), nullable=True, index=True)
    output_kind = Column(String(16), nullable=False)      # WORK_OUTPUT_KINDS
    output_ref = Column(String(255), nullable=True)       # PR number / commit sha
    output_url = Column(Text, nullable=True)
    run_id = Column(UUID(as_uuid=True), nullable=True)
    created_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    # [{asset_id, attachment_id, name, version, read}]
    files = Column(JSONB, nullable=False, default=list, server_default="[]")
    # [{document_id, title, revision_number}]
    specs = Column(JSONB, nullable=False, default=list, server_default="[]")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
