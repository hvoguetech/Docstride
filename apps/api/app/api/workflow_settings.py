"""Active-workflow (methodology profile) setting per repo (atlas #388).

`GET /repos/{owner}/{repo}/workflow` → the resolved active workflow + the available profiles.
`PUT /repos/{owner}/{repo}/workflow` {slug} → set the repo's active workflow (repo scope). The
lifecycle console (and, next, the new-doc picker) follow this without a `?workflow=` override.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..models.user import User
from ..models.workspace import Workspace
from ..services import workflows
from ..core.actors import acts_as_agent
from .issues import get_repository_or_404

router = APIRouter()
workflow_ws_router = APIRouter()  # workspace-scoped (mounted at /workspaces/{slug})


class SetWorkflowRequest(BaseModel):
    slug: str


def _payload(slug: str, resolved_from: str) -> dict:
    wf = workflows.get_workflow(slug)
    return {
        "active": wf["slug"],
        "name": wf["name"],
        "resolved_from": resolved_from,
        "phases": wf["phases"],
        "templates": wf.get("templates", {}),
        "available": workflows.available(),
        "workflows_full": workflows.workflows_full(),
    }


def _ws_or_404(slug: str, db: Session) -> Workspace:
    ws = db.query(Workspace).filter(Workspace.slug == slug).first()
    if not ws:
        raise HTTPException(status_code=404, detail="Workspace not found")
    return ws


def _pipelines_payload(active_slug: str) -> dict:
    """Spec pipelines for a scope (atlas #427): every built-in pipeline (stages expanded), which one
    is active (the scope's workflow's ``spec_pipeline``), and the stage catalog for an editor."""
    from ..services.spec_pipeline import definitions
    from ..services.spec_pipeline.stage import catalog
    return {
        "active": active_slug,
        "pipelines": definitions.all_pipelines(),
        "stage_catalog": catalog(),
    }


@router.get("/workflow")
async def get_active_workflow(
    owner: str, repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    repository = get_repository_or_404(owner, repo, db, current_user)
    slug, resolved_from = workflows.resolve_active_slug(db, repository=repository)
    return _payload(slug, resolved_from)


@router.put("/workflow")
async def set_active_workflow(
    owner: str, repo: str,
    body: SetWorkflowRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    repository = get_repository_or_404(owner, repo, db, current_user)
    if body.slug not in workflows.WORKFLOWS:
        raise HTTPException(status_code=422,
                            detail=f"unknown workflow; expected one of {list(workflows.WORKFLOWS)}")
    workflows.set_active_workflow(db, body.slug, repository=repository, created_by_id=current_user.id)
    return _payload(body.slug, "repo")


@workflow_ws_router.get("/workflow")
async def get_ws_active_workflow(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """The workspace's active workflow + the full profile list (for the Document Templates UI)."""
    ws = _ws_or_404(slug, db)
    active_slug, resolved_from = workflows.resolve_active_slug(db, workspace=ws)
    return _payload(active_slug, resolved_from)


@workflow_ws_router.put("/workflow")
async def set_ws_active_workflow(
    slug: str,
    body: SetWorkflowRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Set the workspace's active workflow. Human + workspace-owner only (a config surface)."""
    if acts_as_agent(current_user):
        raise HTTPException(status_code=403, detail="Only a human can set the workspace methodology")
    ws = _ws_or_404(slug, db)
    if ws.owner_id != current_user.id:
        raise HTTPException(status_code=403, detail="Only the workspace owner can set the methodology")
    if body.slug not in workflows.WORKFLOWS:
        raise HTTPException(status_code=422,
                            detail=f"unknown workflow; expected one of {list(workflows.WORKFLOWS)}")
    workflows.set_active_workflow(db, body.slug, workspace=ws, created_by_id=current_user.id)
    return _payload(body.slug, "workspace")


@router.get("/spec-pipelines")
async def get_repo_spec_pipelines(
    owner: str, repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Spec pipelines + which is active for this repo (its workflow's ``spec_pipeline``, atlas #427)."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    active = workflows.resolve_active_pipeline(db, repository=repository)
    return _pipelines_payload(active["slug"])


@workflow_ws_router.get("/spec-pipelines")
async def get_ws_spec_pipelines(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Spec pipelines + the workspace's active one (its workflow's ``spec_pipeline``, atlas #427)."""
    ws = _ws_or_404(slug, db)
    active = workflows.resolve_active_pipeline(db, workspace=ws)
    return _pipelines_payload(active["slug"])
