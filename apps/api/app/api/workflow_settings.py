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
from ..middleware.auth import get_current_user_or_api_key
from ..models.user import User
from ..services import workflows
from .issues import get_repository_or_404

router = APIRouter()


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
