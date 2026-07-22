"""Document-template authoring API (atlas #372).

Workspace-scoped CRUD over per-document-type structure templates. Reads are open to anyone with
access (agents included — they can discover the effective structure); create/update/delete are
**human + workspace-owner only** (a configuration surface, exactly like agents/skills/document-
categories). This API manages the WORKSPACE layer; the effective structure for a type resolves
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
from ..models.document_category import BUILTIN_CATEGORIES
from ..services import document_template as registry
from ..schemas.document_template import (
    DocumentTemplateUpsert, DocumentTemplateResponse, ResolvedStructureResponse,
)

templates_ws_router = APIRouter()


def _require_human(u: User) -> None:
    if getattr(u, "user_type", "human") == "agent":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Accountability action: only a human can manage document templates")


def _ws_or_404(slug: str, db: Session) -> Workspace:
    ws = db.query(Workspace).filter(Workspace.slug == slug).first()
    if not ws:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    return ws


def _require_owner(ws: Workspace, u: User) -> None:
    if ws.owner_id != u.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only the workspace owner can manage document templates")


def _category_name(slug: str) -> str:
    for s, name, _ctype, _desc in BUILTIN_CATEGORIES:
        if s == slug:
            return name
    return slug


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
    slugs = [s for s, _n, _c, _d in BUILTIN_CATEGORIES]
    for (s,) in (db.query(DocumentTemplate.category_slug)
                 .filter(DocumentTemplate.scope == "workspace",
                         DocumentTemplate.workspace_id == ws.id).all()):
        if s not in slugs:
            slugs.append(s)
    out = []
    for s in slugs:
        used, sections = registry.resolve_sections(db, s, workspace=ws)
        ov = _ws_override(db, ws, s)
        out.append(ResolvedStructureResponse(
            category_slug=s, name=_category_name(s),
            body_md=ov.body_md if ov else "", sections=sections,
            is_override=ov is not None, scope_used="workspace" if ov else "code",
        ))
    return out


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
    _require_owner(ws, current_user)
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
    _require_owner(ws, current_user)
    ov = _ws_override(db, ws, category_slug)
    if ov is None:
        raise HTTPException(status_code=404, detail="No workspace template for this type")
    db.delete(ov)
    db.commit()
    return
