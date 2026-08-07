"""Connector connection mapping (atlas #505, P2) — OUR tenant boundary over the shared CE project.

CE is single-project, so all connections live in one flat project; isolation is entirely ours.
This table maps a workspace's connection to the CE connection id — we store the MAPPING, never the
secret (the secret lives encrypted in CE). Every list/delete filters by ``workspace_id`` here, and
the CE ``external_id`` is workspace-namespaced too (defense in depth).
"""

from __future__ import annotations

import uuid

from sqlalchemy import Column, String, DateTime, ForeignKey, func, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID

from ..core.database import Base


class ConnectorConnection(Base):
    __tablename__ = "connector_connections"
    __table_args__ = (
        UniqueConstraint("workspace_id", "ce_external_id", name="uq_connector_conn_ws_external"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    workspace_id = Column(UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    connector_key = Column(String(120), nullable=False)     # short piece name, e.g. 'openai'
    piece_name = Column(String(200), nullable=False)        # '@activepieces/piece-openai'
    display_name = Column(String(200), nullable=False)
    ce_connection_id = Column(String(120), nullable=False)  # the connection id in Activepieces
    ce_external_id = Column(String(200), nullable=False)    # our namespaced external id (tenant tag)
    # Which connector engine owns this row + its engine-native id — the swap/multi-engine seam
    # (atlas #538). 'activepieces' today; native_ref mirrors ce_connection_id for AP.
    engine = Column(String(40), nullable=False, server_default="activepieces")
    native_ref = Column(String(200), nullable=True)
    created_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
