"""Schemas for the Product entity (atlas: Product-centric workflow)."""

from typing import Any, Optional

from pydantic import BaseModel


class ProductCreate(BaseModel):
    name: str
    description: Optional[str] = None
    slug: Optional[str] = None   # derived from name when omitted


class ProductUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    slug: Optional[str] = None
    business_profile: Optional[dict] = None   # per-product override of the workspace profile (#656)
    # Default document type/category for new feature specs ('' clears it). Add-a-feature journey.
    default_spec_category: Optional[str] = None


class ProductResponse(BaseModel):
    id: str
    name: str
    slug: str
    description: Optional[str] = None
    project_count: int = 0        # bound repositories
    spec_count: int = 0           # documents homed on this product
    # Bound repositories (detail view only) — [{id, name, owner}], so the product view can show the
    # "owns these repos" chips instead of just a count. Owner is the repo owner's username (owner/name).
    projects: Optional[list[dict]] = None
    created_at: Optional[str] = None
    # The workspace Documents folder named after the product — where onboarding/product uploads land (#662).
    folder_id: Optional[str] = None
    # Default document type/category new feature specs inherit (add-a-feature journey).
    default_spec_category: Optional[str] = None
    # Product Model (detail view only): confirmed source of truth + the draft awaiting confirm.
    model: Optional[dict[str, Any]] = None
    model_draft: Optional[dict[str, Any]] = None
    model_confirmed_at: Optional[str] = None
    # Business profile: this product's own override (business_profile) + the EFFECTIVE one it grounds on
    # (own override → workspace default). {website, summary}. (#656)
    business_profile: Optional[dict] = None
    effective_business_profile: Optional[dict] = None
    # The requesting user's effective role on THIS product: 'admin' (workspace owner/admin — full
    # access), 'product_admin', 'member', or None. Lets the UI gate product membership management.
    my_role: Optional[str] = None


class ProductMemberResponse(BaseModel):
    username: str
    email: Optional[str] = None
    role: str                       # 'product_admin' | 'member'
    is_workspace_admin: bool = False  # workspace owner/admin — implicit full access, not removable here


class ProductMemberCreate(BaseModel):
    # Add an EXISTING workspace member to this product. Accept username or email (the box takes either).
    username: Optional[str] = None
    email: Optional[str] = None
    role: str = "member"            # 'product_admin' | 'member'


class ProductMemberUpdate(BaseModel):
    role: str                       # 'product_admin' | 'member'


class OnboardRequest(BaseModel):
    text: Optional[str] = None          # pasted product doc
    document_id: Optional[str] = None   # or an existing workspace doc to onboard from
    document_ids: list[str] = []        # or SEVERAL uploaded/parsed docs (wizard) — concatenated (#654)
