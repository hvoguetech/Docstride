"""Document lifecycle configuration: version labels, custom stages, and the GitHub mirror.

* **Version labels** (``VersionLabel``) — a workspace-defined set (default dev / qa / production).
  ``DocumentVersionLabel`` points a label at ONE revision of a document: (document, label) is unique,
  so putting ``production`` on v5 moves it off v4. A revision may carry several labels. Labels marked
  ``protected`` can only be moved by a human (moving production is a release decision).
* **Stages** (``DocumentStage``) — workspace-defined document stages ("In Review", "Ready for Code"…),
  each mapped to a built-in PHASE so permissions and gates keep working (``PHASE_READINESS``). A
  document stores its chosen stage in ``documents.stage_key``; moving between stages of the same phase
  is free, and phase changes still go through the existing submit / approve / request-changes actions.
* **GitHub mirror** (``GitHubDocMirror``) — per-workspace one-way mirror: when a document's live
  version changes, its markdown is committed to repo/branch/base_path and the commit SHA is stored on
  that revision (``document_revisions.git_commit_sha``).
"""

import uuid

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func

from ..core.database import Base

# Built-in phase → the document readiness value it corresponds to. Gates key on readiness, so a
# custom stage's phase decides what that stage means for permissions.
PHASE_READINESS = {
    "editing": "draft",
    "review": "in_review",
    "rework": "needs_rework",
    "approved": "agent_ready",
    "building": "in_progress",
    "done": "done",
}
READINESS_PHASE = {v: k for k, v in PHASE_READINESS.items()}
PHASES = tuple(PHASE_READINESS)

DEFAULT_LABELS = [
    {"key": "dev", "name": "dev", "color": "#64748B", "protected": False},
    {"key": "qa", "name": "qa", "color": "#F59E0B", "protected": False},
    {"key": "production", "name": "production", "color": "#10B981", "protected": True},
]

# Defaults mirror today's built-in readiness names, so nothing changes until a workspace customizes.
DEFAULT_STAGES = [
    {"key": "draft", "name": "Draft", "color": "#94A3B8", "phase": "editing"},
    {"key": "in_review", "name": "In Review", "color": "#F59E0B", "phase": "review"},
    {"key": "needs_rework", "name": "Needs Rework", "color": "#EF4444", "phase": "rework"},
    {"key": "approved", "name": "Approved", "color": "#10B981", "phase": "approved"},
    {"key": "in_progress", "name": "In Progress", "color": "#3B82F6", "phase": "building"},
    {"key": "done", "name": "Done", "color": "#6366F1", "phase": "done"},
]


class VersionLabel(Base):
    __tablename__ = "version_labels"
    __table_args__ = (UniqueConstraint("workspace_id", "key", name="uq_version_label_ws_key"),)

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id = Column(UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    key = Column(String(40), nullable=False)
    name = Column(String(80), nullable=False)
    color = Column(String(16), nullable=False, default="#64748B", server_default="#64748B")
    protected = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    position = Column(Integer, nullable=False, default=0, server_default="0")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class DocumentVersionLabel(Base):
    __tablename__ = "document_version_labels"
    __table_args__ = (UniqueConstraint("document_id", "label_id", name="uq_doc_version_label"),)

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    document_id = Column(UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    label_id = Column(UUID(as_uuid=True), ForeignKey("version_labels.id", ondelete="CASCADE"), nullable=False)
    revision_id = Column(UUID(as_uuid=True), ForeignKey("document_revisions.id", ondelete="CASCADE"), nullable=False, index=True)
    set_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    set_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class DocumentStage(Base):
    __tablename__ = "document_stages"
    __table_args__ = (UniqueConstraint("workspace_id", "key", name="uq_document_stage_ws_key"),)

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id = Column(UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    key = Column(String(40), nullable=False)
    name = Column(String(80), nullable=False)
    color = Column(String(16), nullable=False, default="#94A3B8", server_default="#94A3B8")
    phase = Column(String(20), nullable=False)   # one of PHASES
    position = Column(Integer, nullable=False, default=0, server_default="0")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class GitHubDocMirror(Base):
    __tablename__ = "github_doc_mirrors"

    workspace_id = Column(UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True)
    repo_full_name = Column(String(200), nullable=False)   # owner/repo
    branch = Column(String(200), nullable=False, default="main", server_default="main")
    base_path = Column(String(300), nullable=False, default="docs/atlas", server_default="docs/atlas")
    enabled = Column(Boolean, nullable=False, default=True, server_default=text("true"))
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
