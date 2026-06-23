"""Issue dependency graph — cross-issue blocking edges.

A row ``(issue_id=A, depends_on_issue_id=B, type='blocks')`` means **B blocks A**
(A depends on B): A is not "ready" until B is closed. This is the Postgres home for
what previously lived in the Dolt ``dependencies`` table (services/beads.py); it backs
the agent ready-queue (``services/issue_graph.get_ready_issues``).

Standardises on ``depends_on_issue_id`` (the column the Dolt INSERT used); the old Dolt
``get_dependencies`` JOINed a non-existent ``depends_on`` column — that bug is not carried
over here.
"""

import uuid

from sqlalchemy import (
    Column,
    String,
    DateTime,
    ForeignKey,
    UniqueConstraint,
    CheckConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func

from ..core.database import Base


class IssueDependency(Base):
    """A directed blocking edge between two issues in the same repository."""

    __tablename__ = "issue_dependencies"

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    issue_id = Column(
        UUID(as_uuid=True),
        ForeignKey("issues.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    depends_on_issue_id = Column(
        UUID(as_uuid=True),
        ForeignKey("issues.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # blocks | related | parent — only 'blocks' affects the ready-queue today.
    type = Column(
        String(32),
        nullable=False,
        default="blocks",
    )
    created_by = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=True,
    )
    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    # Explicit names kept in lock-step with sql/manual/2026-06-23_add_issue_dependencies.sql
    # so create_all and the hand-applied safety-net converge on the same objects.
    __table_args__ = (
        UniqueConstraint(
            "issue_id",
            "depends_on_issue_id",
            "type",
            name="uq_issue_dependencies_edge",
        ),
        # The ``ck`` naming convention wraps this fragment ->
        # ``ck_issue_dependencies_no_self`` (matching the manual SQL).
        CheckConstraint(
            "issue_id <> depends_on_issue_id",
            name="no_self",
        ),
    )

    def __repr__(self) -> str:
        return (
            f"<IssueDependency(issue_id={self.issue_id}, "
            f"depends_on_issue_id={self.depends_on_issue_id}, type={self.type})>"
        )
