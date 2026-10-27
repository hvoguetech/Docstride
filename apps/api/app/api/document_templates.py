"""Document-template authoring API (atlas #372).

Workspace-scoped CRUD over per-document-type structure templates. Reads are open to anyone with
access (agents included — they can discover the effective structure); create/update/delete are
**human-only** and governed by the roles/permissions matrix (resource ``document_templates`` —
owner bypasses; admin manages by default, others read-only, tunable per workspace). This API
manages the WORKSPACE layer; the effective structure for a type resolves
through the ``document_template`` registry (repo → workspace → platform → code default). Platform
code defaults are read-only — deleting a workspace override reverts to them.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..models.user import User
from ..models.workspace import Workspace
from ..models.document_template import DocumentTemplate
from ..models.document_category import BUILTIN_CATEGORIES, DocumentCategory
from ..models.document import ContextType
from ..services import document_template as registry
from ..services import document_categories as catsvc
from ..schemas.document_template import (
    DocumentTemplateUpsert, DocumentTemplateResponse, ResolvedStructureResponse,
    CreateDocumentTypeRequest,
)
from ..core.actors import acts_as_agent

templates_ws_router = APIRouter()


def _require_human(u: User) -> None:
    if acts_as_agent(u):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Accountability action: only a human can manage document templates")


def _ws_or_404(slug: str, db: Session) -> Workspace:
    ws = db.query(Workspace).filter(Workspace.slug == slug).first()
    if not ws:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    return ws


def _require_template_perm(ws: Workspace, u: User, action: str) -> None:
    """Manage-templates gate, governed by the roles/permissions matrix (resource
    ``document_templates``). The workspace owner always passes; other members need the matrix grant
    (admin manages by default, user/customer read-only — tunable per workspace). Replaces the former
    owner-only gate so template management can be delegated by role (atlas)."""
    if ws.owner_id == u.id:
        return
    from ..rbac.enforcer import check_permission
    if not check_permission(u.username, ws.slug, "document_templates", action):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="You don't have permission to manage document templates")


def _category_name(slug: str) -> str:
    for s, name, _ctype, _desc in BUILTIN_CATEGORIES:
        if s == slug:
            return name
    return slug


def _ctype_value(ct) -> str:
    return getattr(ct, "value", ct) or "durable_knowledge"


def _type_meta(slug: str, ws_cats: dict) -> tuple[str, str, str, bool, str | None]:
    """(name, description, context_type, is_builtin, category_id) for a type slug — a workspace
    category wins, else the built-in tuple, else bare defaults."""
    c = ws_cats.get(slug)
    if c is not None:
        return c.name, (c.description or ""), _ctype_value(c.default_context_type), False, str(c.id)
    for s, name, ctype, desc in BUILTIN_CATEGORIES:
        if s == slug:
            return name, (desc or ""), _ctype_value(ctype), True, None
    return slug, "", "durable_knowledge", False, None


def _ws_override(db: Session, ws: Workspace, category_slug: str) -> DocumentTemplate | None:
    return (
        db.query(DocumentTemplate)
        .filter(DocumentTemplate.category_slug == category_slug,
                DocumentTemplate.scope == "workspace",
                DocumentTemplate.workspace_id == ws.id)
        .first()
    )


@templates_ws_router.get("", response_model=list[ResolvedStructureResponse])
async def list_templates(slug: str, db: Session = Depends(get_db),
                         current_user: User = Depends(get_current_user_or_api_key)):
    """Every document type + its effective structure for this workspace (override → platform →
    code default), with a flag for whether the workspace has customized it."""
    ws = _ws_or_404(slug, db)
    # A document TYPE = built-in ∪ workspace category ∪ workspace-template slug.
    ws_cats = {c.slug: c for c in db.query(DocumentCategory)
               .filter(DocumentCategory.workspace_id == ws.id).all()}
    slugs = [s for s, _n, _c, _d in BUILTIN_CATEGORIES]
    for s in ws_cats:
        if s not in slugs:
            slugs.append(s)
    for (s,) in (db.query(DocumentTemplate.category_slug)
                 .filter(DocumentTemplate.scope == "workspace",
                         DocumentTemplate.workspace_id == ws.id).all()):
        if s not in slugs:
            slugs.append(s)
    out = []
    for s in slugs:
        used, sections = registry.resolve_sections(db, s, workspace=ws)
        ov = _ws_override(db, ws, s)
        name, desc, ctype, is_builtin, cat_id = _type_meta(s, ws_cats)
        out.append(ResolvedStructureResponse(
            category_slug=s, name=name, description=desc, context_type=ctype,
            is_builtin=is_builtin, category_id=cat_id,
            body_md=ov.body_md if ov else "", sections=sections,
            is_override=ov is not None, scope_used="workspace" if ov else "code",
        ))
    return out


@templates_ws_router.post("", response_model=ResolvedStructureResponse, status_code=status.HTTP_201_CREATED)
async def create_document_type(slug: str, body: CreateDocumentTypeRequest,
                               db: Session = Depends(get_db),
                               current_user: User = Depends(get_current_user)):
    """Create a document TYPE in one step — the category (name + retrieval bucket) and, optionally,
    its structure template. Human + workspace-owner only (Path A: no separate category step)."""
    _require_human(current_user)
    ws = _ws_or_404(slug, db)
    _require_template_perm(ws, current_user, "create")
    if not body.name.strip():
        raise HTTPException(status_code=422, detail="name is required")
    try:
        ctype = ContextType(body.default_context_type)
    except ValueError:
        raise HTTPException(status_code=422,
                            detail=f"context_type must be one of {[c.value for c in ContextType]}")
    cat_slug = catsvc.slugify(body.name)
    clash = (db.query(DocumentCategory)
             .filter(DocumentCategory.slug == cat_slug,
                     DocumentCategory.workspace_id.in_([ws.id, None])).first())
    if clash is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail=f"A document type with slug '{cat_slug}' already exists")
    cat = DocumentCategory(
        workspace_id=ws.id, slug=cat_slug, name=body.name, description=body.description,
        default_context_type=ctype, sort_order=100, is_builtin=False, created_by_id=current_user.id)
    db.add(cat)
    db.flush()
    has_structure = bool((body.body_md or "").strip())
    if has_structure:
        db.add(DocumentTemplate(
            category_slug=cat_slug, scope="workspace", workspace_id=ws.id,
            body_md=body.body_md, sections=registry.parse_template_md(body.body_md),
            created_by_id=current_user.id))
    db.commit()
    db.refresh(cat)
    _used, sections = registry.resolve_sections(db, cat_slug, workspace=ws)
    return ResolvedStructureResponse(
        category_slug=cat_slug, name=cat.name, description=cat.description or "",
        context_type=ctype.value, is_builtin=False, category_id=str(cat.id),
        body_md=body.body_md if has_structure else "", sections=sections,
        is_override=has_structure, scope_used="workspace" if has_structure else "code")


@templates_ws_router.get("/{category_slug}", response_model=ResolvedStructureResponse)
async def get_template(slug: str, category_slug: str, db: Session = Depends(get_db),
                       current_user: User = Depends(get_current_user_or_api_key)):
    ws = _ws_or_404(slug, db)
    ov = _ws_override(db, ws, category_slug)
    used, sections = registry.resolve_sections(db, category_slug, workspace=ws)
    return ResolvedStructureResponse(
        category_slug=category_slug, name=_category_name(category_slug),
        body_md=ov.body_md if ov else "", sections=sections,
        is_override=ov is not None, scope_used="workspace" if ov else "code",
    )


@templates_ws_router.put("/{category_slug}", response_model=DocumentTemplateResponse)
async def upsert_template(slug: str, category_slug: str, body: DocumentTemplateUpsert,
                          db: Session = Depends(get_db),
                          current_user: User = Depends(get_current_user)):
    """Create/replace this workspace's template for a document type. Human + owner only. Sections
    are parsed from the markdown body server-side."""
    _require_human(current_user)
    ws = _ws_or_404(slug, db)
    _require_template_perm(ws, current_user, "update")
    if not category_slug.strip():
        raise HTTPException(status_code=422, detail="category_slug is required")
    sections = registry.parse_template_md(body.body_md)
    ov = _ws_override(db, ws, category_slug)
    if ov is not None:
        ov.body_md = body.body_md
        ov.sections = sections
        ov.version = (ov.version or 1) + 1
    else:
        ov = DocumentTemplate(
            category_slug=category_slug, scope="workspace", workspace_id=ws.id,
            body_md=body.body_md, sections=sections, created_by_id=current_user.id,
        )
        db.add(ov)
    db.commit()
    db.refresh(ov)
    return DocumentTemplateResponse.model_validate(ov)


@templates_ws_router.delete("/{category_slug}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_template(slug: str, category_slug: str, db: Session = Depends(get_db),
                          current_user: User = Depends(get_current_user)):
    """Delete this workspace's override for a type → reverts to the platform/code default. Human
    + owner only."""
    _require_human(current_user)
    ws = _ws_or_404(slug, db)
    _require_template_perm(ws, current_user, "delete")
    ov = _ws_override(db, ws, category_slug)
    if ov is None:
        raise HTTPException(status_code=404, detail="No workspace template for this type")
    db.delete(ov)
    db.commit()
    return
