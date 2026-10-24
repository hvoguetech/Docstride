"""ApiKey model — additional, scoped agent API keys (gpc_…).

``User.api_key`` remains the principal's single default key (unscoped, no expiry). Rows here are
extra keys an owner/admin mints for an agent user, each optionally:

* **scoped to one project** (``repository_id``) — the key can only reach that repository and
  read its workspace; it never widens what the user's own roles allow, only narrows it, and
* **time-boxed** (``expires_at``) — rejected with 401 once past.

Like ``User.api_key``, only the SHA-256 digest and a display hint are stored (see core.security).
Revocation sets ``revoked_at`` instead of deleting, so the audit trail survives.
"""

from sqlalchemy import Column, String, DateTime, ForeignKey
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func
import uuid

from ..core.database import Base


class ApiKey(Base):
    __tablename__ = "api_keys"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(100), nullable=False)
    key_hash = Column(String(64), nullable=False, unique=True, index=True)
    key_hint = Column(String(16), nullable=False)
    # NULL = every project the user can reach; set = only this project.
    repository_id = Column(UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), nullable=True, index=True)
    expires_at = Column(DateTime(timezone=True), nullable=True)
    last_used_at = Column(DateTime(timezone=True), nullable=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    created_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
