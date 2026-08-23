"""Product — the first-class spine of the PM operating model (atlas: Product-centric workflow).

A Product is one internal application: identity + purpose, and (in a later phase) a validated
"Product Model" — features, personas, glossary, decisions, assumptions, open questions, dependencies
— that the graph substrate keeps coherent. It is workspace-scoped and keyed by its OWN id, NOT a
repo: a product binds to ZERO, one, or many projects (``repositories.product_id``) and owns its
specs/docs (``documents.product_id``), so a repo-less spec is first-class and a multi-repo (or
code-less) product is representable. Additive + ``create_all``-friendly (no DB enum).
"""

import uuid

from sqlalchemy import Column, DateTime, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from ..core.database import Base


class Product(Base):
    __tablename__ = "products"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    workspace_id = Column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False, index=True)
    name = Column(String(200), nullable=False)
    # URL-stable identity within the workspace (the name can change freely; the slug is the handle).
    slug = Column(String(200), nullable=False, index=True)
    # Identity & purpose — what the app is / the problem it solves (the Product Model's top field).
    description = Column(Text, nullable=True)
    # The validated Product Model (Flow 1). ``model`` = confirmed source of truth; ``model_draft`` =
    # the latest agent draft the user is reflecting on before confirming. Shape: {identity, personas,
    # features, glossary, decisions, assumptions, open_questions}.
    model = Column(JSONB, nullable=True)
    model_draft = Column(JSONB, nullable=True)
    model_confirmed_at = Column(DateTime(timezone=True), nullable=True)
    # Per-product OVERRIDE of the workspace business profile (atlas #656): {website, summary}.
    # NULL ⇒ inherit the workspace default (resolved by the API).
    business_profile = Column(JSONB, nullable=True)
    # Default document type/category for NEW feature specs (add-a-feature journey) — a product-scoped
    # /spec inherits this so the spec opens with the right template. NULL = no default (category-less).
    default_spec_category = Column(String(200), nullable=True)
    # A workspace Documents folder named after the product (atlas #662) — created on product create;
    # documents shared during onboarding (and later product uploads) land here. SET NULL if removed.
    folder_id = Column(
        UUID(as_uuid=True), ForeignKey("folders.id", ondelete="SET NULL"), nullable=True, index=True)
    created_by = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    workspace = relationship("Workspace")
    # A product binds to 0..n projects; each repo belongs to ≤1 product (repositories.product_id).
    repositories = relationship("Repository", backref="product")
    # Specs/docs hang off the product directly — repo-independent (documents.product_id).
    documents = relationship("Document", backref="product")

    __table_args__ = (
        UniqueConstraint("workspace_id", "slug", name="uq_product_workspace_slug"),
    )

    def __repr__(self) -> str:
        return f"<Product(id={self.id}, ws={self.workspace_id}, slug={self.slug})>"
