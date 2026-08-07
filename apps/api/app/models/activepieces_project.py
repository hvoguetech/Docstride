"""Workspace → Activepieces project mapping (atlas #505, multi-tenant).

Each workspace maps 1:1 to its own Activepieces project, so connections/flows/MCP are isolated
NATIVELY by AP's project boundary (CE exposes multi-project via the API; only the management UI is
EE). We create the AP project on first connect and record the id here (source of truth); the AP
project also carries ``externalId = workspace.id`` for traceability. See #503 revised design.
"""

from __future__ import annotations

import uuid

from sqlalchemy import Column, String, DateTime, ForeignKey, func
from sqlalchemy.dialects.postgresql import UUID

from ..core.database import Base


class ActivepiecesProject(Base):
    __tablename__ = "activepieces_projects"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    workspace_id = Column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False, unique=True, index=True,
    )
    ap_project_id = Column(String(120), nullable=False)
    # Which connector engine this tenant mapping belongs to (atlas #538 swap seam). AP-specific today.
    engine = Column(String(40), nullable=False, server_default="activepieces")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
