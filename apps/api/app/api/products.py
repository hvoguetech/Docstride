"""Product API (atlas: Product-centric workflow) — mounted at /workspaces/{slug}/products.

A Product is the first-class spine above specs: workspace-scoped, keyed by its own id, optionally
bound to one-or-more projects (repositories.product_id) and owning its specs (documents.product_id).
CRUD + bind/unbind a project. Reads: any workspace member. Mutations: owner/admin. This is Phase 0
(the entity); the validated Product Model + the two intake flows build on top.
"""

import re
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..middleware.auth import get_current_user
from ..models.user import User
from ..models.workspace import Workspace
from ..models.product import Product
from ..models.repository import Repository
from ..models.document import Document
from ..rbac.enforcer import get_user_roles
from ..schemas.product import ProductCreate, ProductUpdate, ProductResponse
from .members import get_workspace_or_404, _require_member_admin

router = APIRouter()


def _require_ws_member(ws: Workspace, current_user: User) -> None:
    """Any workspace member (owner or role-holder) may read products."""
    if ws.owner_id == current_user.id:
        return
    if not get_user_roles(current_user.username, ws.slug):
        raise HTTPException(403, "Access denied")


def _slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").strip().lower()).strip("-")
    return s or "product"


def _unique_slug(db: Session, workspace_id, base: str, exclude_id=None) -> str:
    """A workspace-unique slug: ``base``, then base-2, base-3, … skipping ``exclude_id`` (for rename)."""
    base = _slugify(base)
    candidate, n = base, 1
    while True:
        q = db.query(Product.id).filter(
            Product.workspace_id == workspace_id, Product.slug == candidate)
        if exclude_id is not None:
            q = q.filter(Product.id != exclude_id)
        if q.first() is None:
            return candidate
        n += 1
        candidate = f"{base}-{n}"


def _serialize(db: Session, p: Product) -> ProductResponse:
    project_count = db.query(func.count(Repository.id)).filter(Repository.product_id == p.id).scalar() or 0
    spec_count = db.query(func.count(Document.id)).filter(Document.product_id == p.id).scalar() or 0
    return ProductResponse(
        id=str(p.id), name=p.name, slug=p.slug, description=p.description,
        project_count=int(project_count), spec_count=int(spec_count),
        created_at=str(p.created_at) if p.created_at else None,
    )


def _product_or_404(db: Session, ws: Workspace, product_id: str) -> Product:
    p = db.query(Product).filter(Product.id == product_id, Product.workspace_id == ws.id).first()
    if not p:
        raise HTTPException(404, "Product not found")
    return p


@router.get("", response_model=List[ProductResponse])
async def list_products(
    slug: str, db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    ws = get_workspace_or_404(slug, db)
    _require_ws_member(ws, current_user)
    products = db.query(Product).filter(Product.workspace_id == ws.id).order_by(Product.name).all()
    return [_serialize(db, p) for p in products]


@router.post("", response_model=ProductResponse, status_code=201)
async def create_product(
    slug: str, data: ProductCreate,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    ws = get_workspace_or_404(slug, db)
    _require_member_admin(ws, current_user)
    name = (data.name or "").strip()
    if not name:
        raise HTTPException(400, "Product name is required")
    product = Product(
        workspace_id=ws.id, name=name, description=data.description,
        slug=_unique_slug(db, ws.id, data.slug or name), created_by=current_user.id,
    )
    db.add(product)
    db.commit()
    db.refresh(product)
    return _serialize(db, product)


@router.get("/{product_id}", response_model=ProductResponse)
async def get_product(
    slug: str, product_id: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    ws = get_workspace_or_404(slug, db)
    _require_ws_member(ws, current_user)
    return _serialize(db, _product_or_404(db, ws, product_id))


@router.patch("/{product_id}", response_model=ProductResponse)
async def update_product(
    slug: str, product_id: str, data: ProductUpdate,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    ws = get_workspace_or_404(slug, db)
    _require_member_admin(ws, current_user)
    p = _product_or_404(db, ws, product_id)
    if data.name is not None:
        name = data.name.strip()
        if not name:
            raise HTTPException(400, "Product name cannot be empty")
        p.name = name
    if data.slug is not None:
        p.slug = _unique_slug(db, ws.id, data.slug, exclude_id=p.id)
    if data.description is not None:
        p.description = data.description
    db.commit()
    db.refresh(p)
    return _serialize(db, p)


@router.delete("/{product_id}")
async def delete_product(
    slug: str, product_id: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Delete a product. Its projects/specs are unbound (product_id → NULL), not deleted."""
    ws = get_workspace_or_404(slug, db)
    _require_member_admin(ws, current_user)
    p = _product_or_404(db, ws, product_id)
    db.delete(p)
    db.commit()
    return {"status": "deleted", "id": str(product_id)}


class BindProjectRequest(BaseModel):
    repository_id: str


@router.post("/{product_id}/projects")
async def bind_project(
    slug: str, product_id: str, data: BindProjectRequest,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Bind a workspace project (repo) to this product (many projects → one product)."""
    ws = get_workspace_or_404(slug, db)
    _require_member_admin(ws, current_user)
    p = _product_or_404(db, ws, product_id)
    repo = db.query(Repository).filter(
        Repository.id == data.repository_id, Repository.workspace_id == ws.id).first()
    if not repo:
        raise HTTPException(404, "Project not found in this workspace")
    repo.product_id = p.id
    db.commit()
    return {"status": "bound", "product_id": str(p.id), "repository_id": str(repo.id)}


@router.delete("/{product_id}/projects/{repository_id}")
async def unbind_project(
    slug: str, product_id: str, repository_id: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    ws = get_workspace_or_404(slug, db)
    _require_member_admin(ws, current_user)
    _product_or_404(db, ws, product_id)
    repo = db.query(Repository).filter(
        Repository.id == repository_id, Repository.workspace_id == ws.id,
        Repository.product_id == product_id).first()
    if repo:
        repo.product_id = None
        db.commit()
    return {"status": "unbound", "product_id": str(product_id), "repository_id": str(repository_id)}
