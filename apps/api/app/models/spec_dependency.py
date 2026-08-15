"""SpecDependency — a typed edge between spec objects (SpecOps, atlas #619).

The SpecOps loop created the NODES (acceptance criteria, assumptions, sections, decisions, change
events). This is the missing EDGE: an AC that *rests on* an assumption, or *depends on* another AC.
Those edges are what make "if we remove enterprise SSO, what's affected?" and "which requirements
rest on unvalidated assumptions?" answerable (§12) — for SpecOps structured queries and for the
semantic layer once indexed. Generic + typed so one table covers AC↔assumption / AC↔AC / section↔*.
Additive + ``create_all``-friendly (no DB enum).
"""

import uuid

from sqlalchemy import Column, DateTime, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func

from ..core.database import Base

# Node kinds an edge can connect (validated at the service layer).
NODE_TYPES = ("ac", "section", "assumption", "question")
# Edge kinds. rests_on: AC/section depends on an assumption holding. depends_on: AC needs another AC,
# or is blocked_by an unanswered open question (atlas #612).
DEPENDENCY_KINDS = ("rests_on", "depends_on", "relates_to", "blocked_by")


class SpecDependency(Base):
    """A directed, typed dependency from one spec object to another (from → to)."""

    __tablename__ = "spec_dependencies"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    workspace_id = Column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=True, index=True)
    document_id = Column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    # Nodes are referenced loosely (type + id) — they live in different tables (acceptance_criteria,
    # assumptions, spec_sections), so no single FK. Refs (AC-3 / ASM-7 / section title) are denormalized
    # for display + the feed without re-joining.
    from_type = Column(String(16), nullable=False)
    from_id = Column(String(64), nullable=False, index=True)
    from_ref = Column(String(255), nullable=True)
    to_type = Column(String(16), nullable=False)
    to_id = Column(String(64), nullable=False, index=True)
    to_ref = Column(String(255), nullable=True)
    kind = Column(String(24), nullable=False, default="depends_on")
    note = Column(Text, nullable=True)
    created_by = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    def __repr__(self) -> str:
        return f"<SpecDependency({self.from_ref or self.from_id} -{self.kind}-> {self.to_ref or self.to_id})>"
