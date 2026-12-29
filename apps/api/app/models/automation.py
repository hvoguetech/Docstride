"""Automation workflow models."""

from sqlalchemy import Column, String, DateTime, Text, Boolean, ForeignKey, Integer, JSON, Enum
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship, backref
import uuid
import enum

from ..core.database import Base


class TriggerEvent(str, enum.Enum):
    """Available automation trigger events."""
    ISSUE_CREATED = "issue_created"
    ISSUE_CLOSED = "issue_closed"
    ISSUE_STATE_CHANGED = "issue_state_changed"
    ISSUE_STATUS_CHANGED = "issue_status_changed"   # board status (in_progress / blocked / dev_done)
    ISSUE_LABELED = "issue_labeled"
    ISSUE_ASSIGNED = "issue_assigned"
    CARD_MOVED = "card_moved"
    CARD_CREATED = "card_created"
    FILE_UPLOADED = "file_uploaded"
    COMMENT_ADDED = "comment_added"
    RELEASE_SHIPPED = "release_shipped"
    MILESTONE_CLOSED = "milestone_closed"
    DOCUMENT_REVISED = "document_revised"
    DOCUMENT_REVIEW_SUBMITTED = "document_review_submitted"


class AutomationRule(Base):
    """Automation rule model defining trigger, conditions, and actions."""

    __tablename__ = "automation_rules"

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
    enabled = Column(
        Boolean,
        default=True,
        nullable=False
    )
    trigger_event = Column(
        Enum(TriggerEvent),
        nullable=False,
        index=True
    )
    conditions = Column(
        JSON,
        nullable=False,
        default=list
    )  # Array of {field, op, value}
    condition_match = Column(
        String(10),
        default="all"
    )  # "all" (AND) or "any" (OR)
    actions = Column(
        JSON,
        nullable=False,
        default=list
    )  # Array of {type, params}
    created_by_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=False
    )
    execution_count = Column(
        Integer,
        default=0
    )
    last_executed_at = Column(
        DateTime(timezone=True),
        nullable=True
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
    repository = relationship("Repository", backref="automation_rules")
    created_by = relationship("User", backref="automation_rules")

    def __repr__(self) -> str:
        return f"<AutomationRule(id={self.id}, name={self.name}, trigger={self.trigger_event})>"


class AutomationExecution(Base):
    """Execution log for automation rules."""

    __tablename__ = "automation_executions"

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True
    )
    rule_id = Column(
        UUID(as_uuid=True),
        ForeignKey("automation_rules.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    trigger_event = Column(
        String(50),
        nullable=False
    )
    event_data = Column(
        JSON,
        nullable=False
    )  # Snapshot of the event that triggered this
    conditions_matched = Column(
        Boolean,
        nullable=False
    )
    actions_executed = Column(
        JSON,
        nullable=False,
        default=list
    )  # Results of each action
    success = Column(
        Boolean,
        nullable=False
    )
    error_message = Column(
        Text,
        nullable=True
    )
    executed_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )

    # Relationships
    # Cascade deletes in Python (create_all() won't add DB ondelete to existing
    # tables), so deleting a rule removes its execution history without a 500.
    rule = relationship(
        "AutomationRule",
        backref=backref("executions", cascade="all, delete-orphan"),
    )

    def __repr__(self) -> str:
        return f"<AutomationExecution(id={self.id}, rule_id={self.rule_id}, success={self.success})>"
