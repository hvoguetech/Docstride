"""Schemas for the Product entity (atlas: Product-centric workflow)."""

from typing import Optional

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
