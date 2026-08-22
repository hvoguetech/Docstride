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


class ProductResponse(BaseModel):
    id: str
    name: str
    slug: str
    description: Optional[str] = None
    project_count: int = 0        # bound repositories
    spec_count: int = 0           # documents homed on this product
    created_at: Optional[str] = None
    # Product Model (detail view only): confirmed source of truth + the draft awaiting confirm.
    model: Optional[dict[str, Any]] = None
    model_draft: Optional[dict[str, Any]] = None
    model_confirmed_at: Optional[str] = None


class OnboardRequest(BaseModel):
    text: Optional[str] = None          # pasted product doc
    document_id: Optional[str] = None   # or an existing workspace doc to onboard from
    document_ids: list[str] = []        # or SEVERAL uploaded/parsed docs (wizard) — concatenated (#654)
