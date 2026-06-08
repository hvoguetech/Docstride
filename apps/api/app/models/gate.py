"""Transition gate models."""

from sqlalchemy import Column, String, DateTime, Text, Boolean, ForeignKey, JSON
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
import uuid

from ..core.database import Base


class TransitionGate(Base):
    """Transition gate model defining conditions that must pass before an issue can change state."""

    __tablename__ = "transition_gates"

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True
    )
    repository_id = Column(
        UUID(as_uuid=True),
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    name = Column(
        String(255),
        nullable=False
    )
    description = Column(
        Text,
        nullable=True
    )
    from_state = Column(
        String(50),
        nullable=False
    )  # "open", "in_progress", "in_review", "closed", or "*" for any
    to_state = Column(
        String(50),
        nullable=False
    )  # "open", "in_progress", "in_review", "closed"
    conditions = Column(
        JSON,
        nullable=False,
        default=list
    )
    # conditions is an array of:
    # { "type": "document_approved", "params": { "title_contains": "Design Spec" } }
    # { "type": "all_docs_approved" }
    # { "type": "has_linked_pr", "params": { "state": "merged" } }
    # { "type": "has_linked_document" }
    # { "type": "all_comments_resolved" }
    # { "type": "has_assignee" }
    enabled = Column(
        Boolean,
        default=True,
        nullable=False
    )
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
    repository = relationship("Repository", backref="transition_gates")

    def __repr__(self) -> str:
        return f"<TransitionGate(id={self.id}, name={self.name}, from={self.from_state}, to={self.to_state})>"
