"""Test-case specs — specified-but-not-yet-implemented checks (plan §9).

A :class:`TestCaseSpec` is the *middle* of the three entities in plan §9.1: the
acceptance criterion is the contract, the executed ``test_case`` (models/ci.py) is
the real test that ran, and this is the **specified check** that bridges them —
produced by the PRD→test extraction agent, reviewed by a human, and later *bound*
to an executed ``test_case`` once implemented.

Crucially it has **no file_path** (the code does not exist yet), so it is a
separate entity from the strict-identity ``test_case`` — conflating them would
break strict identity. Every spec is evidence-anchored to a verbatim PRD span and
lands in ``proposed``; only a human moves it to ``confirmed``/``rejected``.
"""

from sqlalchemy import Column, String, Text, DateTime, ForeignKey, Index
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
import uuid

from ..core.database import Base

# Human-owned lifecycle (the agent only ever creates rows in 'proposed').
TEST_CASE_SPEC_STATUSES = ("proposed", "confirmed", "rejected")
# Mirrors AC category vocabulary.
TEST_CASE_SPEC_CATEGORIES = ("functional", "performance", "security", "ux")


class TestCaseSpec(Base):
    """A specified, not-yet-implemented check that verifies an acceptance criterion."""

    __test__ = False  # not a pytest test class despite the Test* name
    __tablename__ = "test_case_specs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    document_id = Column(
        UUID(as_uuid=True),
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    section_id = Column(
        UUID(as_uuid=True),
        ForeignKey("spec_sections.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    repository_id = Column(
        UUID(as_uuid=True),
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    title = Column(String(500), nullable=False)
    steps = Column(Text, nullable=True)  # given/when/then or step list
    category = Column(String(20), nullable=False, default="functional")

    # Verbatim PRD span this was extracted from, re-verified as a substring at
    # extraction time (the determinism guardrail, plan §9.4). Evidence anchor.
    source_span = Column(Text, nullable=True)

    acceptance_criterion_id = Column(
        UUID(as_uuid=True),
        ForeignKey("acceptance_criteria.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # Links to an executed test_case.identifier once the test is implemented (plan §9.2).
    bound_test_identifier = Column(String(64), nullable=True, index=True)

    status = Column(String(16), nullable=False, default="proposed")  # human-owned transition
    authored_by_type = Column(String(16), nullable=False, default="agent")

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    # Relationships
    document = relationship("Document", backref="test_case_specs")
    section = relationship("SpecSection", backref="test_case_specs")
    repository = relationship("Repository", backref="test_case_specs")
    acceptance_criterion = relationship("AcceptanceCriterion", backref="test_case_specs")

    __table_args__ = (
        Index("ix_test_case_specs_document_status", "document_id", "status"),
    )

    def __repr__(self) -> str:
        return f"<TestCaseSpec(id={self.id}, status={self.status}, title={self.title!r})>"
