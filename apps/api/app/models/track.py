"""Tracks and phases (docs/agent-loop-plan.md, step 1).

A **track** is a workspace's kind of delivery (mobile, backend, docs …); it decides which **phases** an
issue goes through — e.g. mobile: implement → build APK → device test → review. A repo has a default
track and an issue has one track, plus an optional per-issue phase override (``issues.phases``). The
phases in effect are resolved in ``services/phases.py``.

Hierarchy (phase 2, §2.3): a track may extend one parent (one level). The child stores only what differs —
its own ``phases`` rows are phases it changed (same key as the parent's) or added, ``removed_phase_keys`` the
parent's phases it dropped — and ``services/phases.py`` flattens the two into the child's phases.
"""

import uuid

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from ..core.database import Base


class Track(Base):
    __tablename__ = "tracks"
    __table_args__ = (UniqueConstraint("workspace_id", "key", name="uq_tracks_workspace_key"),)

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id = Column(UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    key = Column(String(40), nullable=False)          # stable slug, e.g. mobile
    label = Column(String(80), nullable=False)
    parent_track_id = Column(UUID(as_uuid=True), ForeignKey("tracks.id", ondelete="SET NULL"), nullable=True)
    removed_phase_keys = Column(JSONB, nullable=True)   # a child: the parent's phases it dropped
    is_default = Column(Boolean, nullable=False, default=False, server_default="false")
    sort = Column(Integer, nullable=False, default=0, server_default="0")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    phases = relationship("PhaseTemplate", order_by="PhaseTemplate.position", cascade="all, delete-orphan",
                          back_populates="track")
    parent = relationship("Track", remote_side=[id], foreign_keys=[parent_track_id])

    def __repr__(self) -> str:
        return f"<Track(key={self.key}, workspace={self.workspace_id})>"


class PhaseTemplate(Base):
    """One phase of a track, in order. ``owner`` = {"kind": "agent_role", "role"} | {"kind": "agent",
    "username"} | {"kind": "person", "username"?}; ``produces`` = {"artifact": kind} | {"check": kind};
    ``requires`` = earlier phase keys; ``auto`` = {"command": slug} run when the phase is handed to."""
    __tablename__ = "phase_templates"
    __table_args__ = (UniqueConstraint("track_id", "key", name="uq_phase_templates_track_key"),)

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    track_id = Column(UUID(as_uuid=True), ForeignKey("tracks.id", ondelete="CASCADE"), nullable=False)
    position = Column(Integer, nullable=False, default=0, server_default="0")
    key = Column(String(40), nullable=False)
    label = Column(String(80), nullable=False)
    owner = Column(JSONB, nullable=False)
    produces = Column(JSONB, nullable=True)
    requires = Column(JSONB, nullable=True)
    auto = Column(JSONB, nullable=True)
    after_subtasks = Column(Boolean, nullable=False, default=False, server_default="false")
    # On a child track: the phase of the flattened list this one follows (NULL = first). Phase 2.
    after_key = Column(String(40), nullable=True)

    track = relationship("Track", back_populates="phases")

    def as_dict(self) -> dict:
        out = {"key": self.key, "label": self.label, "owner": self.owner}
        if self.produces:
            out["produces"] = self.produces
        if self.requires:
            out["requires"] = self.requires
        if self.auto:
            out["auto"] = self.auto
        if self.after_subtasks:
            out["after_subtasks"] = True
        return out
