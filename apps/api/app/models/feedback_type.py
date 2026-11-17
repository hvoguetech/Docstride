"""Feedback types (docs/agent-loop-plan.md, step 5 follow-up): the kinds of feedback a workspace gives and what
each one does.

A feedback item stores only its type's ``key`` (``feedback_items.severity``), so renaming, recolouring or
changing what a type does applies to every open note at once. Blocker, Should and Nit are built in (they exist
for every workspace and can be hidden, never deleted); owners and admins add more. The four behaviours:

* ``sends_back``       — a person's note of this type, added while the round waits for review, sends the work
                         back and opens the next round. A type that sends back always blocks closing.
* ``blocks_closing``   — an open note of this type keeps "No open blocker feedback" in Definition of done unmet.
* ``person_only_drop`` — an agent can't mark a note of this type Won't fix; only a person can.
* ``counts_in_live``   — open notes of this type count in Agents live's "Open blockers" and the digest line.

Managed through ``services/feedback_types.py``.
"""

import uuid

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func

from ..core.database import Base

FEEDBACK_TYPE_COLORS = ("red", "amber", "grey", "blue", "green", "purple")
FEEDBACK_TYPE_BEHAVIOURS = ("sends_back", "blocks_closing", "person_only_drop", "counts_in_live")


class FeedbackType(Base):
    __tablename__ = "feedback_types"
    __table_args__ = (UniqueConstraint("workspace_id", "key", name="uq_feedback_types_workspace_key"),)

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id = Column(UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    key = Column(String(16), nullable=False)             # a short slug; what feedback_items.severity stores
    label = Column(String(40), nullable=False)
    color = Column(String(12), nullable=False, default="grey", server_default="grey")   # FEEDBACK_TYPE_COLORS
    position = Column(Integer, nullable=False, default=0, server_default="0")
    is_builtin = Column(Boolean, nullable=False, default=False, server_default="false")
    hidden = Column(Boolean, nullable=False, default=False, server_default="false")
    sends_back = Column(Boolean, nullable=False, default=False, server_default="false")
    blocks_closing = Column(Boolean, nullable=False, default=False, server_default="false")
    person_only_drop = Column(Boolean, nullable=False, default=False, server_default="false")
    counts_in_live = Column(Boolean, nullable=False, default=False, server_default="false")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    def __repr__(self) -> str:
        return f"<FeedbackType(key={self.key}, workspace={self.workspace_id})>"
