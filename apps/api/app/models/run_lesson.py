"""Run lessons — reflection memory (atlas #259).

After a task-bearing run closes, the reflection engine (services/reflect_engine) distills the
run's trace into concise, reusable lessons — "when using X, do Y first." A lesson is
agent-DRAFTED and starts ``proposed``: advisory only, it does NOT influence future runs until a
HUMAN promotes it (``promoted``) — the same draft-vs-release accountability split enforced across
the platform. Promoted lessons are surfaced into the next session's ``get_agent_context`` as an
advisory block (like carryover — informational, never part of ``assemble_context`` ranking).

Scope is a repository, optionally narrowed to a stack/framework so a Next.js lesson doesn't leak
into a Python project. A later step embeds the lesson text (reusing ``llm_router.embed`` +
pgvector, as issue_embeddings already do) for similarity recall; this table is that store's home.
"""

from sqlalchemy import Column, String, Text, DateTime, ForeignKey, Index
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
from pgvector.sqlalchemy import Vector
import uuid

from ..core.database import Base

# Lifecycle: agent drafts -> human reviews. Only ``promoted`` feeds future runs.
LESSON_STATUSES = ("proposed", "promoted", "dismissed")
# Matches IssueEmbedding.EMBEDDING_DIM / DEDUP_EMBEDDING_MODEL (text-embedding-3-small).
EMBEDDING_DIM = 1536
# What the lesson is scoped to. ``repo`` = always applies here; ``stack`` = a project_type
# (python|nextjs|java-spring-boot); ``framework`` = a finer library/tool the lesson names.
LESSON_SCOPES = ("repo", "stack", "framework")
# Engineering Memory (atlas #519/#520): a lesson is one typed knowledge UNIT distilled from a
# run. ``lesson`` is the legacy/default (a plain reusable takeaway); the richer types let recall
# and the UI distinguish an architecture ``decision`` from a bug ``root_cause`` etc. Plain string,
# validated at the write layer (like LESSON_STATUSES/LESSON_SCOPES) — no DB enum.
LESSON_UNIT_TYPES = ("lesson", "decision", "root_cause", "pattern", "gotcha", "component_note")


class RunLesson(Base):
    __tablename__ = "run_lessons"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)

    repository_id = Column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    workspace_id = Column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="SET NULL"), nullable=True,
    )
    # Provenance: the run reflected on + the human who promoted/dismissed. SET NULL so pruning a
    # run or offboarding a user never deletes the lesson.
    source_run_id = Column(UUID(as_uuid=True), ForeignKey("agent_runs.id", ondelete="SET NULL"), nullable=True)
    issue_id = Column(UUID(as_uuid=True), ForeignKey("issues.id", ondelete="SET NULL"), nullable=True, index=True)
    reviewed_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    lesson = Column(Text, nullable=False)                 # the concise takeaway (the unit statement)
    trigger = Column(Text, nullable=True)                 # "when using X…" — when the lesson applies
    scope_kind = Column(String(16), nullable=False, default="repo", server_default="repo")  # LESSON_SCOPES
    scope_value = Column(String(80), nullable=True)       # e.g. "nextjs" for scope_kind="stack"
    status = Column(String(16), nullable=False, default="proposed", server_default="proposed", index=True)
    evidence = Column(JSONB, nullable=True)               # {event_ids: [...], outcome: str, ...}

    # Engineering Memory (atlas #519/#520): the KIND of knowledge unit (LESSON_UNIT_TYPES) and the
    # parent Engineering Memory Record (a Document(context_type=decision)) this unit was distilled
    # alongside. ``record_document_id`` is SET NULL so pruning the record never deletes the unit;
    # legacy lessons carry unit_type='lesson' + a NULL record.
    unit_type = Column(String(20), nullable=False, default="lesson", server_default="lesson")
    record_document_id = Column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="SET NULL"), nullable=True, index=True,
    )

    # Semantic recall (atlas #259): lesson text embedded (reusing llm_router.embed → pgvector, as
    # issue_embeddings do) so get_agent_context surfaces the lessons most RELEVANT to a task, not
    # just the most recent. NULL when no embed key (fail-open) or not yet embedded.
    content_hash = Column(String(64), nullable=True)      # sha256(lesson+trigger); skip re-embed if unchanged
    embedding = Column(Vector(EMBEDDING_DIM), nullable=True)
    embedding_model = Column(String(64), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    reviewed_by = relationship("User", foreign_keys=[reviewed_by_id])

    __table_args__ = (
        Index("ix_run_lessons_repo_status", "repository_id", "status"),
    )

    def __repr__(self) -> str:
        return f"<RunLesson(id={self.id}, status={self.status}, scope={self.scope_kind}:{self.scope_value})>"
