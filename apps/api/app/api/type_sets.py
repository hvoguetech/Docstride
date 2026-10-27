"""Type-set membership API (atlas — Types redesign).

Workspace-scoped reads/writes over which document types belong to a **set** (a workflow) and which
is the **starred default** (preselected in New Document). Reads are open to any member (agents
included — they can discover the active set); membership writes are **human-only** and governed by
the same roles/permissions gate as document templates (resource ``document_templates``).

Activation of a set (which workflow is active) is unchanged — it stays on
``PUT /workspaces/{slug}/workflow`` (``workflow_settings``). This router only manages set contents.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..models.user import User
from ..models.workspace import Workspace
from ..models.document_category import BUILTIN_CATEGORIES, DocumentCategory
from ..models.document_template import DocumentTemplate
from ..services import type_sets as svc
from ..services import workflows as wf
from ..core.actors import acts_as_agent

type_sets_ws_router = APIRouter()


class MemberRequest(BaseModel):
    category_slug: str


def _ws_or_404(slug: str, db: Session) -> Workspace:
    ws = db.query(Workspace).filter(Workspace.slug == slug).first()
    if not ws:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    return ws


def _require_manage(ws: Workspace, u: User) -> None:
    """Human + manage-templates permission (owner bypasses; else the roles/permissions matrix grant
    on resource ``document_templates``) — a set's contents are a document-templates config surface."""
    if acts_as_agent(u):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Accountability action: only a human can manage type sets")
    if ws.owner_id == u.id:
        return
    from ..rbac.enforcer import check_permission
    if not check_permission(u.username, ws.slug, "document_templates", "update"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="You don't have permission to manage type sets")


def _valid_type_slugs(db: Session, ws: Workspace) -> set[str]:
    """Every document-type slug that exists for this workspace: built-ins ∪ workspace categories ∪
    workspace template overrides — so membership can never reference a non-existent type."""
    slugs = {s for s, _n, _c, _d in BUILTIN_CATEGORIES}
    slugs |= {c.slug for c in db.query(DocumentCategory)
              .filter(DocumentCategory.workspace_id == ws.id).all()}
    slugs |= {s for (s,) in db.query(DocumentTemplate.category_slug)
              .filter(DocumentTemplate.scope == "workspace",
                      DocumentTemplate.workspace_id == ws.id).all()}
    return slugs


def _known_workflow(slug: str) -> None:
    if slug not in wf.WORKFLOWS:
        raise HTTPException(status_code=422,
                            detail=f"unknown set; expected one of {list(wf.WORKFLOWS)}")


@type_sets_ws_router.get("")
async def list_type_sets(slug: str, db: Session = Depends(get_db),
                         current_user: User = Depends(get_current_user_or_api_key)):
    """Every set (workflow) with its resolved members, starred default, count, and which is active."""
    ws = _ws_or_404(slug, db)
    return svc.sets_overview(db, ws)


@type_sets_ws_router.post("/{workflow_slug}/members", status_code=status.HTTP_204_NO_CONTENT)
async def add_type_to_set(slug: str, workflow_slug: str, body: MemberRequest,
                          db: Session = Depends(get_db),
                          current_user: User = Depends(get_current_user)):
    """Add a document type to a set. Materializes the code-default set first if untouched."""
    ws = _ws_or_404(slug, db)
    _require_manage(ws, current_user)
    _known_workflow(workflow_slug)
    if body.category_slug not in _valid_type_slugs(db, ws):
        raise HTTPException(status_code=404, detail=f"Unknown document type '{body.category_slug}'")
    svc.add_member(db, ws, workflow_slug, body.category_slug, current_user.id)
    return


@type_sets_ws_router.delete("/{workflow_slug}/members/{category_slug}",
                            status_code=status.HTTP_204_NO_CONTENT)
async def remove_type_from_set(slug: str, workflow_slug: str, category_slug: str,
                               db: Session = Depends(get_db),
                               current_user: User = Depends(get_current_user)):
    """Remove a document type from a set (it stays available to specs, just hidden from New
    Document). Promotes a new default if the removed type was the default."""
    ws = _ws_or_404(slug, db)
    _require_manage(ws, current_user)
    _known_workflow(workflow_slug)
    svc.remove_member(db, ws, workflow_slug, category_slug, current_user.id)
    return


@type_sets_ws_router.put("/{workflow_slug}/default", status_code=status.HTTP_204_NO_CONTENT)
async def set_set_default(slug: str, workflow_slug: str, body: MemberRequest,
                          db: Session = Depends(get_db),
                          current_user: User = Depends(get_current_user)):
    """Make a type the starred default (preselected in New Document) for a set."""
    ws = _ws_or_404(slug, db)
    _require_manage(ws, current_user)
    _known_workflow(workflow_slug)
    if body.category_slug not in _valid_type_slugs(db, ws):
        raise HTTPException(status_code=404, detail=f"Unknown document type '{body.category_slug}'")
    svc.set_default(db, ws, workflow_slug, body.category_slug, current_user.id)
    return
