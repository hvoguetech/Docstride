"""Custom document-approval workflows: ordered stages, each gated by an LLM/HTTP call (atlas #679).

A workspace defines an ``ApprovalWorkflow`` = an ordered list of ``ApprovalStage``s. Each stage's GATE
is a custom ``Command`` (action_type webhook or prompt) that returns ``{verdict: pass|fail, response,
question}``. Running a workflow over a document creates an ``ApprovalRun`` that walks the stages: a
gate PASS advances; the final pass drives the document's real approval (signoff+lock); a gate FAIL
posts the gate's question to the stage's ``responsible_user`` and blocks. Each gate evaluation is
recorded as an ``ApprovalStageResult`` (verdict + response + the CommandInvocation + any question).

Accountability: a human configures the gates and STARTS the run, and answering a blocking question is
human-only — so an LLM gate can advance or ask, but the final approval is anchored to the human who
started the run (see approval_engine)."""

import uuid

from sqlalchemy import (
    Column, String, Text, Boolean, Integer, DateTime, ForeignKey, UniqueConstraint, func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from ..core.database import Base

APPROVAL_RUN_STATUSES = ("running", "blocked", "approved", "rejected", "cancelled")
GATE_VERDICTS = ("pass", "fail", "error")


class ApprovalWorkflow(Base):
    __tablename__ = "approval_workflows"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    workspace_id = Column(UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"),
                          nullable=False, index=True)
    name = Column(String(200), nullable=False)
    description = Column(Text, nullable=True)
    enabled = Column(Boolean, nullable=False, default=True, server_default="true")
    created_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    stages = relationship("ApprovalStage", back_populates="workflow",
                          order_by="ApprovalStage.position",
                          cascade="all, delete-orphan")


class ApprovalStage(Base):
    __tablename__ = "approval_stages"
    __table_args__ = (
        UniqueConstraint("workflow_id", "position", name="uq_approval_stage_workflow_position"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    workflow_id = Column(UUID(as_uuid=True), ForeignKey("approval_workflows.id", ondelete="CASCADE"),
                         nullable=False, index=True)
    position = Column(Integer, nullable=False)          # 0-based order within the workflow
    name = Column(String(200), nullable=False)
    # The gate: a custom Command (webhook → external LLM service, or prompt → in-app LLM) that returns
    # the gate contract {verdict, response, question}. SET NULL = the stage can't run until re-bound.
    gate_command_id = Column(UUID(as_uuid=True), ForeignKey("commands.id", ondelete="SET NULL"),
                             nullable=True, index=True)
    # Who gets the question when this stage's gate FAILS.
    responsible_user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"),
                                 nullable=True, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    workflow = relationship("ApprovalWorkflow", back_populates="stages")
    gate_command = relationship("Command", foreign_keys=[gate_command_id])
    responsible_user = relationship("User", foreign_keys=[responsible_user_id])


class ApprovalRun(Base):
    __tablename__ = "approval_runs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    workflow_id = Column(UUID(as_uuid=True), ForeignKey("approval_workflows.id", ondelete="CASCADE"),
                         nullable=False, index=True)
    document_id = Column(UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"),
                         nullable=False, index=True)
    workspace_id = Column(UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"),
                          nullable=False, index=True)
    current_position = Column(Integer, nullable=False, default=0, server_default="0")
    status = Column(String(16), nullable=False, default="running", server_default="running", index=True)
    started_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    workflow = relationship("ApprovalWorkflow")
    results = relationship("ApprovalStageResult", back_populates="run",
                           order_by="ApprovalStageResult.created_at",
                           cascade="all, delete-orphan")


class ApprovalStageResult(Base):
    """One gate evaluation of one stage in a run — the audit trail of every advance/ask decision."""

    __tablename__ = "approval_stage_results"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    run_id = Column(UUID(as_uuid=True), ForeignKey("approval_runs.id", ondelete="CASCADE"),
                    nullable=False, index=True)
    stage_id = Column(UUID(as_uuid=True), ForeignKey("approval_stages.id", ondelete="SET NULL"),
                      nullable=True, index=True)
    position = Column(Integer, nullable=False)
    verdict = Column(String(10), nullable=True)         # pass | fail | error (GATE_VERDICTS)
    response = Column(Text, nullable=True)              # the gate's human-readable rationale
    # The question posted on FAIL (SpecQuestion) + the CommandInvocation that produced the verdict.
    question_id = Column(UUID(as_uuid=True), ForeignKey("spec_questions.id", ondelete="SET NULL"),
                         nullable=True)
    invocation_id = Column(UUID(as_uuid=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    run = relationship("ApprovalRun", back_populates="results")
