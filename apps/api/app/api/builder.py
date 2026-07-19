"""Builder mode — attach an existing GitHub repo, scan it, provision a preview (atlas #302).

Flag-gated (``BUILDER_ATTACH_REPO_ENABLED``, off by default) — a NEW, isolated surface that touches
no existing routing and nothing the spec workflow reads/writes. Endpoints:

- ``POST /builder/scan``    — scan any GitHub repo → run recipe (stateless; public repos need no token)
- ``POST /builder/connect`` — scan our repo's GitHub coords + persist a ConnectedRepo (confirm gate)
- ``POST /builder/preview`` — provision a live preview from the connected repo's recipe (#305)
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..core.config import settings
from ..core.database import get_db
from ..middleware.auth import get_current_user
from ..models.connected_repo import ConnectedRepo
from ..models.user import User
from ..services import github_scan
from .documents import get_repository_or_404

router = APIRouter()


def _require_enabled() -> None:
    if not settings.BUILDER_ATTACH_REPO_ENABLED:
        raise HTTPException(status_code=404, detail="builder attach-repo mode is not enabled")


def _github_coords(repository) -> Optional[tuple[str, str]]:
    owner = getattr(repository, "github_owner", None)
    name = getattr(repository, "github_repo", None)
    if owner and name:
        return owner, name
    url = getattr(repository, "github_url", None)
    if url and "github.com/" in url:
        tail = url.split("github.com/", 1)[1].rstrip("/")
        if tail.endswith(".git"):
            tail = tail[:-4]
        parts = tail.split("/")
        if len(parts) >= 2:
            return parts[0], parts[1]
    return None


class ScanRequest(BaseModel):
    github_owner: str
    github_repo: str
    branch: Optional[str] = None


@router.post("/scan")
def scan(body: ScanRequest, current_user: User = Depends(get_current_user)):
    """Scan a GitHub repo → detected run recipe (stateless). Public repos need no token."""
    _require_enabled()
    recipe = github_scan.scan_repo(body.github_owner, body.github_repo, branch=body.branch)
    return recipe.model_dump()


class ConnectRequest(BaseModel):
    owner: str            # our repository coords (owner username / repo name)
    repo: str
    branch: Optional[str] = None


@router.post("/connect")
def connect(body: ConnectRequest, db: Session = Depends(get_db),
            current_user: User = Depends(get_current_user)):
    """Scan the repo's GitHub coords + upsert a ConnectedRepo (the human-confirm gate reads this)."""
    _require_enabled()
    repository = get_repository_or_404(body.owner, body.repo, db, current_user)
    coords = _github_coords(repository)
    if not coords:
        raise HTTPException(status_code=400, detail="repository has no GitHub coordinates to scan")
    gh_owner, gh_repo = coords

    token = None
    if getattr(repository, "workspace_id", None):
        try:
            from ..services import github_install
            token = github_install.installation_token(db, repository.workspace_id)
        except Exception:
            token = None  # public repo / no install → unauthenticated scan

    branch = body.branch or getattr(repository, "github_default_branch", None)
    recipe = github_scan.scan_repo(gh_owner, gh_repo, branch=branch, token=token)

    cr = db.query(ConnectedRepo).filter(ConnectedRepo.repository_id == repository.id).first()
    if cr is None:
        cr = ConnectedRepo(repository_id=repository.id, workspace_id=getattr(repository, "workspace_id", None))
        db.add(cr)
    cr.github_full_name = f"{gh_owner}/{gh_repo}"
    cr.default_branch = branch
    cr.run_recipe = recipe.model_dump()
    cr.recipe_confidence = recipe.confidence
    cr.scan_status = "detected"
    db.commit()
    db.refresh(cr)
    return {"connected_repo_id": str(cr.id), "recipe": recipe.model_dump(),
            "confidence": recipe.confidence, "notes": recipe.notes}


class PreviewRequest(BaseModel):
    owner: str
    repo: str


@router.post("/preview")
def preview(body: PreviewRequest, db: Session = Depends(get_db),
            current_user: User = Depends(get_current_user)):
    """Provision a live preview from the connected repo's recipe (Neon branch + Freestyle, #305)."""
    _require_enabled()
    repository = get_repository_or_404(body.owner, body.repo, db, current_user)
    cr = db.query(ConnectedRepo).filter(ConnectedRepo.repository_id == repository.id).first()
    if cr is None or not cr.run_recipe:
        raise HTTPException(status_code=400, detail="connect + scan the repo first")

    from ..services import preview_provisioning
    result = preview_provisioning.provision_preview(
        db, repository, spec_name=f"builder-{repository.name}", run_recipe=cr.run_recipe)

    if result.get("freestyle_env_id"):
        cr.active_vm_id = result["freestyle_env_id"]
        db.commit()
    if not result.get("preview_url"):
        raise HTTPException(status_code=502, detail=result.get("reason") or "preview provisioning failed")
    return {"preview_url": result["preview_url"], "connected_repo_id": str(cr.id),
            "neon_branch_id": result.get("neon_branch_id")}
