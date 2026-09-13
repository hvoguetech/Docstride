"""ProductMember — per-product access grant (pivot: two-level access control).

Product membership is SEPARATE from workspace membership. A workspace admin adds people to the
workspace; a PRODUCT admin then grants specific people access to a product. A plain workspace member
sees only the products they've been granted — not every product in the workspace. Workspace
owner/admins have full access to every product and do NOT need a row here.

Mirrors ``RepositoryMember`` (per-project confinement). Enforced in app/api/products.py.
"""

import uuid

from sqlalchemy import Column, DateTime, ForeignKey, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func

from ..core.database import Base

# Roles a product membership can carry. 'product_admin' can add/remove members and manage the
# product; 'member' can see and work in the product but not manage its access.
PRODUCT_MEMBER_ROLES = ("product_admin", "member")


class ProductMember(Base):
    __tablename__ = "product_members"

    product_id = Column(
        UUID(as_uuid=True),
        ForeignKey("products.id", ondelete="CASCADE"),
        primary_key=True,
    )
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
        index=True,
    )
    role = Column(String(32), nullable=False, server_default="member")
    granted_by = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    def __repr__(self) -> str:
        return f"<ProductMember(product_id={self.product_id}, user_id={self.user_id}, role={self.role})>"
