"""Document-category API — list (repo + workspace scope) and manage (workspace scope).

Categories are the human-facing editorial classification of documents (Architecture,
Product Spec, Design Doc, …). Reads are open to anyone with access; creating/editing/
deleting categories is **human-only and workspace owner-or-admin only** (atlas #655), matching the
accountability model. Platform built-ins (workspace_id IS NULL) are read-only — they anchor the stable
context_type mappings and cannot be renamed or deleted.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..core.access import ensure_repo_access
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..models.user import User
from ..models.workspace import Workspace
from ..models.repository import Repository
from ..models.document_category import DocumentCategory
from ..models.document import ContextType
from ..rbac.enforcer import get_user_roles
from ..services import document_categories as svc
from ..schemas.document_category import (
    DocumentCategoryResponse, DocumentCategoryCreate, DocumentCategoryUpdate,
)
from ..core.actors import acts_as_agent

categories_repo_router = APIRouter()
categories_ws_router = APIRouter()


def _require_human(current_user: User) -> None:
    if acts_as_agent(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Accountability action: only a human can manage document categories",
        )


def _repo_or_404(owner: str, repo: str, db: Session, current_user: User) -> Repository:
    repository = (
        db.query(Repository).join(User, Repository.owner_id == User.id)
        .filter(User.username == owner, Repository.name == repo)
        .first()
    )
    if not repository:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")
    ensure_repo_access(repository, current_user, db)
    return repository


def _ws_or_404(slug: str, db: Session) -> Workspace:
    ws = db.query(Workspace).filter(Workspace.slug == slug).first()
    if not ws:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    return ws


def _require_ws_manager(ws: Workspace, current_user: User) -> None:
    """Manage document categories = the workspace OWNER or an ADMIN-role member (mirrors _ws_access
    is_manager elsewhere). Owner-only was too strict — a workspace admin manages every other workspace
    surface, so it should manage document types too (atlas #655)."""
    if ws.owner_id == current_user.id:
        return
    if "admin" in (get_user_roles(current_user.username, ws.slug) or []):
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Only the workspace owner or an admin can manage document categories",
    )


# ── repository scope (read-only: the categories this project can use) ──────────

@categories_repo_router.get("", response_model=list[DocumentCategoryResponse])
async def list_repo_categories(
    owner: str, repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),  # agents pick a category on upload
):
    """Categories available to this repo = platform built-ins ∪ its workspace's categories."""
    repository = _repo_or_404(owner, repo, db, current_user)
    cats = svc.list_visible(db, repository.workspace_id)
    return [DocumentCategoryResponse.model_validate(c) for c in cats]


# ── workspace scope (manage) ───────────────────────────────────────────────────

@categories_ws_router.get("", response_model=list[DocumentCategoryResponse])
async def list_ws_categories(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Built-ins + this workspace's own categories."""
    ws = _ws_or_404(slug, db)
    cats = svc.list_visible(db, ws.id)
    return [DocumentCategoryResponse.model_validate(c) for c in cats]


@categories_ws_router.post("", response_model=DocumentCategoryResponse, status_code=status.HTTP_201_CREATED)
async def create_ws_category(
    slug: str,
    body: DocumentCategoryCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Add a category to this workspace — human + workspace owner-or-admin only."""
    _require_human(current_user)
    ws = _ws_or_404(slug, db)
    _require_ws_manager(ws, current_user)

    cat_slug = svc.slugify(body.slug or body.name)
    # Unique within (workspace, slug); also reject collisions with a built-in slug to avoid
    # ambiguous resolution (a workspace category shadowing a platform one).
    clash = (
        db.query(DocumentCategory)
        .filter(
            DocumentCategory.slug == cat_slug,
            DocumentCategory.workspace_id.in_([ws.id, None]),
        )
        .first()
    )
    if clash is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail=f"A category with slug '{cat_slug}' already exists")

    cat = DocumentCategory(
        workspace_id=ws.id,
        slug=cat_slug,
        name=body.name,
        description=body.description,
        default_context_type=ContextType(body.default_context_type),
        sort_order=body.sort_order,
        is_builtin=False,
        created_by_id=current_user.id,
    )
    db.add(cat)
    db.commit()
    db.refresh(cat)
    return DocumentCategoryResponse.model_validate(cat)


def _ws_category_or_404(db: Session, ws: Workspace, category_id: uuid.UUID) -> DocumentCategory:
    cat = (
        db.query(DocumentCategory)
        .filter(DocumentCategory.id == category_id, DocumentCategory.workspace_id == ws.id)
        .first()
    )
    if cat is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Category not found in this workspace (built-ins are not editable)",
        )
    return cat


@categories_ws_router.patch("/{category_id}", response_model=DocumentCategoryResponse)
async def update_ws_category(
    slug: str,
    category_id: uuid.UUID,
    body: DocumentCategoryUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Edit a workspace category — human + workspace owner-or-admin only. Built-ins are not editable."""
    _require_human(current_user)
    ws = _ws_or_404(slug, db)
    _require_ws_manager(ws, current_user)
    cat = _ws_category_or_404(db, ws, category_id)

    data = body.model_dump(exclude_unset=True)
    if "default_context_type" in data and data["default_context_type"] is not None:
        cat.default_context_type = ContextType(data.pop("default_context_type"))
    else:
        data.pop("default_context_type", None)
    for field, value in data.items():
        setattr(cat, field, value)
    db.commit()
    db.refresh(cat)
    return DocumentCategoryResponse.model_validate(cat)


@categories_ws_router.delete("/{category_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_ws_category(
    slug: str,
    category_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a workspace category — human + workspace owner-or-admin only. Documents keep existing
    (category_id is set NULL by the FK)."""
    _require_human(current_user)
    ws = _ws_or_404(slug, db)
    _require_ws_manager(ws, current_user)
    cat = _ws_category_or_404(db, ws, category_id)
    db.delete(cat)
    db.commit()
    return
