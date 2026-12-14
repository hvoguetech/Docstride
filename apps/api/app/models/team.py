"""Team models — named sets of workspace members (atlas #404).

A Team is a WORKSPACE-scoped group of people you grant access to as a unit — the FGA
``group`` grantee. Distinct from issue Groups (models/group.py, which organize issues).
Team membership is mirrored into OpenFGA as ``group:<team_id>#member@user:<username>`` so
a doc/folder share (or workspace role) can be granted to a whole team. Behind
RBAC_FGA_ENABLED; the tables are the source of truth, FGA is the dual-write mirror.
"""

import uuid

from sqlalchemy import Column, String, DateTime, Text, ForeignKey, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship

from ..core.database import Base


class Team(Base):
    __tablename__ = "teams"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    workspace_id = Column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name = Column(String(100), nullable=False)
    description = Column(Text, nullable=True)
    # How the team looks in lists: an icon key ("rocket") and a palette colour ("pink"). Optional.
    icon = Column(String(32), nullable=True)
    color = Column(String(16), nullable=True)
    # A team can confer a workspace role on its members (atlas: teams as an access unit). null = the
    # team is just a group (sharing / @-grants); set (admin/user/customer) = members are treated as
    # holding that role for PROJECT access (resolved in core/access.py:workspace_roles).
    granted_role = Column(String(32), nullable=True)
    created_by = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True,
    )
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False,
    )

    workspace = relationship("Workspace", backref="teams")
    members = relationship("TeamMember", backref="team", cascade="all, delete-orphan")

    __table_args__ = (
        UniqueConstraint("workspace_id", "name", name="uq_team_workspace_name"),
    )

    def __repr__(self) -> str:
        return f"<Team(id={self.id}, name={self.name}, workspace_id={self.workspace_id})>"


class TeamMember(Base):
    __tablename__ = "team_members"

    team_id = Column(
        UUID(as_uuid=True), ForeignKey("teams.id", ondelete="CASCADE"), primary_key=True,
    )
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True, index=True,
    )
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    user = relationship("User")

    def __repr__(self) -> str:
        return f"<TeamMember(team_id={self.team_id}, user_id={self.user_id})>"
