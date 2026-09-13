"""Product API (atlas: Product-centric workflow) — mounted at /workspaces/{slug}/products.

A Product is the first-class spine above specs: workspace-scoped, keyed by its own id, optionally
bound to one-or-more projects (repositories.product_id) and owning its specs (documents.product_id).
CRUD + bind/unbind a project. Reads: any workspace member. Mutations: owner/admin. This is Phase 0
(the entity); the validated Product Model + the two intake flows build on top.
"""

import logging
import re
import uuid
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
from ..models.document import Document, DocumentRevision, Folder
from ..models.product_member import ProductMember, PRODUCT_MEMBER_ROLES
from ..rbac.enforcer import get_user_roles, can_manage_members
from ..schemas.product import (
    ProductCreate, ProductUpdate, ProductResponse, OnboardRequest,
    ProductMemberResponse, ProductMemberCreate, ProductMemberUpdate,
)
from ..services import product_onboard
from .members import get_workspace_or_404, _require_member_admin

router = APIRouter()
logger = logging.getLogger(__name__)


def _assert_name_unique(db: Session, workspace_id, name: str, *, exclude_id=None) -> None:
    """Product names are unique within a workspace, case-insensitively (atlas #662). 409 on clash."""
    q = db.query(Product.id).filter(
        Product.workspace_id == workspace_id, func.lower(Product.name) == name.lower())
    if exclude_id is not None:
        q = q.filter(Product.id != exclude_id)
    if q.first() is not None:
        raise HTTPException(409, f"A product named '{name}' already exists in this workspace")


def _ensure_product_folder(db: Session, ws: Workspace, product: Product) -> Optional[str]:
    """Resolve-or-create a workspace-root Documents folder named after the product (atlas #662) and
    link it on ``product.folder_id``. Documents shared during onboarding (and later product uploads)
    land here. Idempotent; best-effort (a folder hiccup must not fail product creation). Returns the id."""
    from ..api.folders import folder_ltree_label
    from ..rbac import fga
    try:
        if product.folder_id:
            existing = db.query(Folder).filter(Folder.id == product.folder_id).first()
            if existing is not None:
                return str(existing.id)
        name = (product.name or "Product").strip()
        # Reuse a same-named root folder if one exists (product names are unique, so this is the
        # product's own folder on a retry / pre-existing folder), else create it.
        folder = (db.query(Folder)
                  .filter(Folder.workspace_id == ws.id, Folder.parent_id.is_(None),
                          func.lower(Folder.name) == name.lower()).first())
        if folder is None:
            new_id = uuid.uuid4()
            folder = Folder(id=new_id, workspace_id=ws.id, repository_id=None, parent_id=None,
                            name=name, path=folder_ltree_label(name, new_id))
            db.add(folder); db.flush()
            try:
                fga.set_folder_workspace(folder.id, ws.slug, parent_id=None)
            except Exception:
                logger.warning("FGA folder registration failed for product folder %s", folder.id, exc_info=True)
        # Tag the root folder as this product's (pivot: per-product Knowledge). Descendants inherit
        # product_id on create, so the whole subtree is a first-class product knowledge base.
        folder.product_id = product.id
        product.folder_id = folder.id
        return str(folder.id)
    except Exception:
        logger.warning("could not ensure product folder for %s", product.id, exc_info=True)
        return None


def _require_ws_member(ws: Workspace, current_user: User) -> None:
    """Any workspace member (owner or role-holder) may read products."""
    if ws.owner_id == current_user.id:
        return
    if not get_user_roles(current_user.username, ws.slug):
        raise HTTPException(403, "Access denied")


def _is_ws_admin(ws: Workspace, user: User) -> bool:
    """Workspace owner or admin — implicit full access to every product in the workspace."""
    return ws.owner_id == user.id or can_manage_members(user.username, ws.slug)


def _product_role(db: Session, ws: Workspace, product: Product, user: User) -> Optional[str]:
    """The user's EFFECTIVE role on this product: 'admin' (workspace owner/admin — full access),
    else their ProductMember role ('product_admin' | 'member'), else None (no access)."""
    if _is_ws_admin(ws, user):
        return "admin"
    row = (db.query(ProductMember)
           .filter(ProductMember.product_id == product.id, ProductMember.user_id == user.id)
           .first())
    return row.role if row else None


def _require_product_member(db: Session, ws: Workspace, product: Product, user: User) -> str:
    """Read/work access to a product: workspace admin, or an explicit product member."""
    role = _product_role(db, ws, product, user)
    if role is None:
        raise HTTPException(403, "You don't have access to this product")
    return role


def _require_product_admin(db: Session, ws: Workspace, product: Product, user: User) -> str:
    """Manage a product's membership/settings: workspace admin, or a product_admin."""
    role = _product_role(db, ws, product, user)
    if role not in ("admin", "product_admin"):
        raise HTTPException(403, "Only a product admin can manage this product")
    return role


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


def _effective_business_profile(db: Session, p: Product) -> Optional[dict]:
    """The product's own business_profile override, else its workspace's default (#656)."""
    if p.business_profile:
        return p.business_profile
    ws = db.query(Workspace).filter(Workspace.id == p.workspace_id).first()
    return ws.business_profile if ws else None


def _serialize(db: Session, p: Product, *, detail: bool = False,
               viewer: Optional[User] = None, ws: Optional[Workspace] = None) -> ProductResponse:
    project_count = db.query(func.count(Repository.id)).filter(Repository.product_id == p.id).scalar() or 0
    spec_count = db.query(func.count(Document.id)).filter(Document.product_id == p.id).scalar() or 0
    # Named bound-repo list for the product view's "owns these repos" chips (detail only). The list
    # view keeps just the count — projects stays None there to avoid an extra join per card.
    projects = None
    if detail:
        rows = (db.query(Repository.id, Repository.name, User.username)
                .join(User, Repository.owner_id == User.id)
                .filter(Repository.product_id == p.id)
                .order_by(Repository.name).all())
        projects = [{"id": str(rid), "name": name, "owner": owner} for (rid, name, owner) in rows]
    return ProductResponse(
        id=str(p.id), name=p.name, slug=p.slug, description=p.description,
        project_count=int(project_count), spec_count=int(spec_count),
        projects=projects,
        created_at=str(p.created_at) if p.created_at else None,
        folder_id=str(p.folder_id) if p.folder_id else None,   # product Documents folder (#662)
        default_spec_category=getattr(p, "default_spec_category", None),

        # The Model is only carried on the detail/onboard/confirm views (kept out of the list).
        model=(p.model if detail else None),
        model_draft=(p.model_draft if detail else None),
        model_confirmed_at=(str(p.model_confirmed_at) if (detail and p.model_confirmed_at) else None),
        business_profile=(p.business_profile if detail else None),
        effective_business_profile=(_effective_business_profile(db, p) if detail else None),
        my_role=(_product_role(db, ws, p, viewer) if (viewer is not None and ws is not None) else None),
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
    q = db.query(Product).filter(Product.workspace_id == ws.id)
    if not _is_ws_admin(ws, current_user):
        # Plain workspace members see ONLY the products they've been granted (pivot: per-product access).
        q = (q.join(ProductMember, ProductMember.product_id == Product.id)
              .filter(ProductMember.user_id == current_user.id))
    products = q.order_by(Product.name).all()
    return [_serialize(db, p) for p in products]


@router.post("", response_model=ProductResponse, status_code=201)
async def create_product(
    slug: str, data: ProductCreate,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    ws = get_workspace_or_404(slug, db)
    # Any workspace member can create a product (pivot decision) — the creator becomes its first
    # product_admin (seeded below). Product management (members/settings) stays gated to that role.
    _require_ws_member(ws, current_user)
    name = (data.name or "").strip()
    if not name:
        raise HTTPException(400, "Product name is required")
    _assert_name_unique(db, ws.id, name)
    product = Product(
        workspace_id=ws.id, name=name, description=data.description,
        slug=_unique_slug(db, ws.id, data.slug or name), created_by=current_user.id,
    )
    db.add(product)
    db.flush()   # need product.id before creating its Documents folder
    _ensure_product_folder(db, ws, product)   # a folder named after the product (atlas #662)
    # Seed the standard folder + docs skeleton under that folder (atlas #663) — best-effort.
    if product.folder_id:
        root = db.query(Folder).filter(Folder.id == product.folder_id).first()
        if root is not None:
            from ..services.product_scaffold import scaffold_product
            scaffold_product(db, ws, product, root, current_user)
    # Seed the creator as this product's first admin (pivot: per-product access control).
    db.add(ProductMember(product_id=product.id, user_id=current_user.id,
                         role="product_admin", granted_by=current_user.id))
    db.commit()
    db.refresh(product)
    return _serialize(db, product, detail=True, viewer=current_user, ws=ws)


@router.get("/{product_id}", response_model=ProductResponse)
async def get_product(
    slug: str, product_id: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    ws = get_workspace_or_404(slug, db)
    p = _product_or_404(db, ws, product_id)
    _require_product_member(db, ws, p, current_user)
    return _serialize(db, p, detail=True, viewer=current_user, ws=ws)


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
        if name.lower() != (p.name or "").lower():
            _assert_name_unique(db, ws.id, name, exclude_id=p.id)   # #662
        p.name = name
        # Keep the product's Documents folder in sync with the rename (best-effort; skip on clash).
        f = db.query(Folder).filter(Folder.id == p.folder_id).first() if p.folder_id else None
        if f is not None and f.name != name:
            clash = (db.query(Folder.id)
                     .filter(Folder.workspace_id == ws.id, Folder.parent_id.is_(None),
                             func.lower(Folder.name) == name.lower(), Folder.id != f.id).first())
            if clash is None:
                f.name = name
        elif f is None:
            _ensure_product_folder(db, ws, p)   # backfill a folder for pre-#662 products
    if data.slug is not None:
        p.slug = _unique_slug(db, ws.id, data.slug, exclude_id=p.id)
    if data.description is not None:
        p.description = data.description
    if data.business_profile is not None:
        p.business_profile = data.business_profile or None   # {} / empty ⇒ clear the override (#656)
    if data.default_spec_category is not None:
        p.default_spec_category = (data.default_spec_category or None)   # '' ⇒ clear the default
    db.commit()
    db.refresh(p)
    return _serialize(db, p, detail=True)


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


class BindDocumentRequest(BaseModel):
    document_id: str


@router.post("/{product_id}/documents")
async def bind_document(
    slug: str, product_id: str, data: BindDocumentRequest,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Attach an existing workspace spec/document to this product (sets ``documents.product_id``) and
    re-home it into the product's Documents folder — so a pre-existing spec (e.g. one made via /spec)
    becomes part of the product: an enhance target + a product-first grounding source. Member/admin-
    gated. A doc belongs to ≤1 product, so this reassigns if it was on another."""
    ws = get_workspace_or_404(slug, db)
    _require_member_admin(ws, current_user)
    p = _product_or_404(db, ws, product_id)
    doc = db.query(Document).filter(
        Document.id == data.document_id, Document.workspace_id == ws.id).first()
    if not doc:
        raise HTTPException(404, "Document not found in this workspace")
    doc.product_id = p.id
    fid = _ensure_product_folder(db, ws, p)  # re-home into the product's folder (best-effort)
    if fid:
        doc.folder_id = uuid.UUID(fid)
    db.commit()
    return {"status": "bound", "product_id": str(p.id), "document_id": str(doc.id)}


@router.delete("/{product_id}/documents/{document_id}")
async def unbind_document(
    slug: str, product_id: str, document_id: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Detach a spec/document from this product (``product_id`` → NULL). Leaves the doc + its folder
    in place; only the product link is removed. Member/admin-gated."""
    ws = get_workspace_or_404(slug, db)
    _require_member_admin(ws, current_user)
    _product_or_404(db, ws, product_id)
    doc = db.query(Document).filter(
        Document.id == document_id, Document.workspace_id == ws.id,
        Document.product_id == product_id).first()
    if doc:
        doc.product_id = None
        db.commit()
    return {"status": "unbound", "product_id": str(product_id), "document_id": str(document_id)}


# ── Flow 1: onboard (draft a Product Model to reflect back) → confirm ──────────────────────────────
# NOTE: onboard is a SYNC def on purpose — the LLM call is blocking, so FastAPI runs it in a
# threadpool and it never blocks the event loop (no run/Celery machinery for this interactive step).


@router.post("/{product_id}/onboard", response_model=ProductResponse)
def onboard_product(
    slug: str, product_id: str, data: OnboardRequest,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Draft a Product Model from a pasted doc or an existing workspace document. Stored as the draft
    (``model_draft``) for the user to reflect on and confirm — it does NOT become source of truth yet."""
    ws = get_workspace_or_404(slug, db)
    _require_member_admin(ws, current_user)
    p = _product_or_404(db, ws, product_id)

    # Assemble the source from pasted text + any referenced docs (one or several, #654). Each doc
    # contributes its current-revision markdown (uploaded files were parsed by the doc pipeline).
    parts: list[str] = []
    if (data.text or "").strip():
        parts.append(data.text.strip())
    doc_ids = list(dict.fromkeys([*(data.document_ids or []), *([data.document_id] if data.document_id else [])]))
    for did in doc_ids:
        doc = db.query(Document).filter(Document.id == did, Document.workspace_id == ws.id).first()
        if not doc:
            raise HTTPException(404, f"Document {did} not found in this workspace")
        rev = db.query(DocumentRevision).filter(
            DocumentRevision.id == doc.current_revision_id).first() if doc.current_revision_id else None
        txt = (rev.content_text if rev else "") or ""
        if txt.strip():
            parts.append(f"# {doc.title}\n\n{txt}" if doc.title else txt)
    source = "\n\n---\n\n".join(parts).strip()
    if not source:
        raise HTTPException(400, "Provide text or a document to onboard.")

    # Ground the draft in the BUSINESS (atlas #656): prepend the effective business profile so the model
    # (and its thesis) understand the company the product serves.
    bp = _effective_business_profile(db, p)
    biz = (bp or {}).get("summary") if isinstance(bp, dict) else None

    try:
        model = product_onboard.draft_model(db, p, source, business_context=(biz or None))
    except (ValueError, RuntimeError) as e:
        raise HTTPException(400, str(e))
    p.model_draft = model
    db.commit()
    db.refresh(p)
    return _serialize(db, p, detail=True)


@router.post("/{product_id}/model/confirm", response_model=ProductResponse)
async def confirm_model(
    slug: str, product_id: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Promote the drafted Product Model to the confirmed source of truth (the reflect-and-confirm
    step). Accountability sits with humans — the agent drafts, a person confirms."""
    from datetime import datetime, timezone
    ws = get_workspace_or_404(slug, db)
    _require_member_admin(ws, current_user)
    p = _product_or_404(db, ws, product_id)
    if not p.model_draft:
        raise HTTPException(400, "Nothing to confirm — onboard a doc first.")
    p.model = p.model_draft
    p.model_confirmed_at = datetime.now(timezone.utc)
    # Auto-refresh the product scaffold non-destructively (atlas #663 follow-up): confirming the model
    # is the onboard/enhance milestone, so pick up any new/updated seed templates for UNTOUCHED
    # generated docs. User-edited generated docs and authored docs are always preserved.
    if p.folder_id:
        try:
            root = db.query(Folder).filter(Folder.id == p.folder_id).first()
            if root is not None:
                from ..services.product_scaffold import scaffold_product
                scaffold_product(db, ws, p, root, current_user)
        except Exception:
            logger.warning("scaffold refresh on model confirm failed for %s", p.id, exc_info=True)
    db.commit()
    db.refresh(p)
    return _serialize(db, p, detail=True)


class ModelDraftUpdate(BaseModel):
    product_model: dict                       # the full edited Product Model


class ModelRefineRequest(BaseModel):
    product_model: Optional[dict] = None      # current (possibly edited) draft; else the stored draft
    answers: list[dict] = []                  # [{"question": str, "answer": str}] resolving open questions


@router.patch("/{product_id}/model/draft", response_model=ProductResponse)
def update_model_draft(
    slug: str, product_id: str, data: ModelDraftUpdate,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Save human edits to the DRAFT Product Model (Flow 1 editable draft). Replaces model_draft; it only
    becomes the source of truth on confirm — agent drafts, a human edits + confirms."""
    ws = get_workspace_or_404(slug, db)
    _require_member_admin(ws, current_user)
    p = _product_or_404(db, ws, product_id)
    if not isinstance(data.product_model, dict):
        raise HTTPException(400, "model must be an object")
    p.model_draft = data.product_model
    db.commit()
    db.refresh(p)
    return _serialize(db, p, detail=True)


@router.post("/{product_id}/model/refine", response_model=ProductResponse)
def refine_model_draft(
    slug: str, product_id: str, data: ModelRefineRequest,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Re-draft the model incorporating answers to its open questions (Flow 1 resolve loop). Refines the
    posted (edited) draft when given, else the stored draft. Stays a draft — the human still confirms."""
    ws = get_workspace_or_404(slug, db)
    _require_member_admin(ws, current_user)
    p = _product_or_404(db, ws, product_id)
    prior = data.product_model if isinstance(data.product_model, dict) else p.model_draft
    if not isinstance(prior, dict):
        raise HTTPException(400, "No draft to refine — onboard a doc first.")
    bp = _effective_business_profile(db, p)
    biz = (bp or {}).get("summary") if isinstance(bp, dict) else None
    try:
        refined = product_onboard.refine_model(db, p, prior, data.answers or [], business_context=(biz or None))
    except (ValueError, RuntimeError) as e:
        raise HTTPException(400, str(e))
    p.model_draft = refined
    db.commit()
    db.refresh(p)
    return _serialize(db, p, detail=True)


# ── Product membership (pivot: two-level access control) ──────────────────────────────────────────
# A product admin grants EXISTING workspace members access to a product; a plain member sees only the
# products they belong to. Workspace owner/admins have implicit full access. Mirrors the per-project
# grant flow in members.py.

def _user_by_username_or_404(db: Session, username: str) -> User:
    u = db.query(User).filter(User.username == username).first()
    if not u:
        raise HTTPException(404, f"User '{username}' not found")
    return u


def _member_row(db: Session, ws: Workspace, target: User) -> ProductMemberResponse:
    return ProductMemberResponse(
        username=target.username, email=getattr(target, "email", None),
        role="product_admin" if _is_ws_admin(ws, target) else "member",
        is_workspace_admin=_is_ws_admin(ws, target),
    )


@router.get("/{product_id}/members", response_model=List[ProductMemberResponse])
async def list_product_members(
    slug: str, product_id: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Roster of a product's members. Any product member may view it."""
    ws = get_workspace_or_404(slug, db)
    p = _product_or_404(db, ws, product_id)
    _require_product_member(db, ws, p, current_user)
    rows = (db.query(ProductMember, User)
            .join(User, ProductMember.user_id == User.id)
            .filter(ProductMember.product_id == p.id).all())
    out: list[ProductMemberResponse] = []
    seen: set[str] = set()
    for pm, u in rows:
        seen.add(u.username)
        out.append(ProductMemberResponse(
            username=u.username, email=getattr(u, "email", None), role=pm.role,
            is_workspace_admin=_is_ws_admin(ws, u)))
    # The workspace owner always has implicit access — surface them even without an explicit row.
    owner = db.query(User).filter(User.id == ws.owner_id).first()
    if owner and owner.username not in seen:
        out.append(ProductMemberResponse(
            username=owner.username, email=getattr(owner, "email", None),
            role="product_admin", is_workspace_admin=True))
    out.sort(key=lambda m: (not m.is_workspace_admin, m.role != "product_admin", m.username.lower()))
    return out


@router.post("/{product_id}/members", response_model=ProductMemberResponse, status_code=201)
async def add_product_member(
    slug: str, product_id: str, data: ProductMemberCreate,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Grant an EXISTING workspace member access to this product (product admins only)."""
    ws = get_workspace_or_404(slug, db)
    p = _product_or_404(db, ws, product_id)
    _require_product_admin(db, ws, p, current_user)
    role = data.role if data.role in PRODUCT_MEMBER_ROLES else "member"

    # Resolve the target user — email or username (the box takes either).
    target: Optional[User] = None
    ident = (data.email or data.username or "").strip()
    if not ident:
        raise HTTPException(400, "A username or email is required")
    if "@" in ident:
        target = db.query(User).filter(func.lower(User.email) == ident.lower()).first()
    if target is None:
        target = db.query(User).filter(User.username == ident).first()
    if target is None:
        raise HTTPException(404, "No such user — they must already be a member of this workspace")

    # Product admins can only add people who are ALREADY in the workspace (they can't invite new users).
    if not (ws.owner_id == target.id or get_user_roles(target.username, ws.slug)):
        raise HTTPException(
            400, f"{target.username} isn't a member of this workspace yet — add them to the workspace first")

    row = (db.query(ProductMember)
           .filter(ProductMember.product_id == p.id, ProductMember.user_id == target.id).first())
    if row:
        row.role = role
    else:
        db.add(ProductMember(product_id=p.id, user_id=target.id, role=role, granted_by=current_user.id))
    db.commit()
    return ProductMemberResponse(
        username=target.username, email=getattr(target, "email", None), role=role,
        is_workspace_admin=_is_ws_admin(ws, target))


@router.patch("/{product_id}/members/{username}", response_model=ProductMemberResponse)
async def update_product_member(
    slug: str, product_id: str, username: str, data: ProductMemberUpdate,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Change a product member's role (product admins only)."""
    ws = get_workspace_or_404(slug, db)
    p = _product_or_404(db, ws, product_id)
    _require_product_admin(db, ws, p, current_user)
    role = data.role if data.role in PRODUCT_MEMBER_ROLES else "member"
    target = _user_by_username_or_404(db, username)
    row = (db.query(ProductMember)
           .filter(ProductMember.product_id == p.id, ProductMember.user_id == target.id).first())
    if not row:
        raise HTTPException(404, "That user isn't a member of this product")
    row.role = role
    db.commit()
    return ProductMemberResponse(
        username=target.username, email=getattr(target, "email", None), role=role,
        is_workspace_admin=_is_ws_admin(ws, target))


@router.delete("/{product_id}/members/{username}")
async def remove_product_member(
    slug: str, product_id: str, username: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Revoke a member's access to this product (product admins only)."""
    ws = get_workspace_or_404(slug, db)
    p = _product_or_404(db, ws, product_id)
    _require_product_admin(db, ws, p, current_user)
    target = _user_by_username_or_404(db, username)
    (db.query(ProductMember)
     .filter(ProductMember.product_id == p.id, ProductMember.user_id == target.id).delete())
    db.commit()
    return {"status": "removed", "username": username}
