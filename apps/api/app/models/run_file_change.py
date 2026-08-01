"""Run file changes — the authoritative surface a run touched (atlas #519/#521, Engineering
Memory P2).

Where the Engineering Memory Record (a Document) narrates a completed task and RunLesson units
carry its takeaways, this table is the STRUCTURAL spine: one row per (run, file) the run edited or
wrote, derived DETERMINISTICALLY from the run's trace events (Edit/Write/MultiEdit/NotebookEdit
tool_use payloads — no LLM), tagged with a repo-relative path, a lightweight ``component_key``
(the file's module/area), and whether it is a test. Linking file → component → record → run makes
the record's "Files Changed / Regression Tests / Related Components" authoritative and answers
"what do we know about the auth module?" by aggregating every record/lesson/run that touched it.
"""

from sqlalchemy import Column, String, Boolean, DateTime, ForeignKey, Index, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
import uuid

from ..core.database import Base

# How the file was touched, from the tool that touched it. Plain strings (no DB enum), validated
# at the write layer — matches the rest of the run/lesson models.
FILE_CHANGE_KINDS = ("edit", "write")


class RunFileChange(Base):
    __tablename__ = "run_file_changes"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)

    # The run that touched the file. CASCADE: a pruned run drops its file rows (they are pure
    # derived data, re-derivable from the trace).
    run_id = Column(
        UUID(as_uuid=True), ForeignKey("agent_runs.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    # The Engineering Memory Record this change was attributed to, when one was written. SET NULL
    # so superseding/pruning a record never deletes the structural row.
    record_document_id = Column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="SET NULL"),
        nullable=True, index=True,
    )
    # Denormalized tenant dims (from the run) so a component view queries without a run join.
    repository_id = Column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=True, index=True,
    )
    workspace_id = Column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="SET NULL"), nullable=True,
    )

    file_path = Column(String(1024), nullable=False)     # repo-relative, best-effort normalized
    component_key = Column(String(512), nullable=False)  # the file's module/area (dir-based)
    change_kind = Column(String(16), nullable=False, default="edit")  # FILE_CHANGE_KINDS
    is_test = Column(Boolean, nullable=False, default=False)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    run = relationship("AgentRun")

    __table_args__ = (
        # One row per (run, file): re-deriving a run's changes is idempotent.
        UniqueConstraint("run_id", "file_path", name="uq_run_file_changes_run_file"),
        # The component-aggregation query: "everything touching component X in this repo".
        Index("ix_run_file_changes_repo_component", "repository_id", "component_key"),
    )

    def __repr__(self) -> str:
        return f"<RunFileChange(run={self.run_id}, path={self.file_path}, component={self.component_key})>"
