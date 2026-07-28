"""External-tracker sync: Repository↔external-project mapping + manual resync.

Repo-scoped, owner-authed config for the outbound (P2) / two-way (P3) engine. One mapping
per (repository, provider); 1:1 with an external project/team in v1. "Resync now" is the
manual durability escape hatch (re-enqueue outbound pushes) while the periodic reconcile
sweep is deferred (see #417).

* ``sync_repo_router`` → /repos/{owner}/{repo}/sync
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..core.access import ensure_repo_access
from ..core.database import get_db
from ..middleware.auth import get_current_user
from ..models.issue import Issue
from ..models.repository import Repository
from ..models.sync_integration import (
    AUTO_CLOSE_POLICIES, MAPPING_DIRECTIONS, SYNC_PROVIDERS, ProjectSyncMapping,
)
from ..models.user import User
from ..schemas.sync import (
    ExternalProjectOut, ExternalStateOut, ResyncResult, SyncMappingIn, SyncMappingOut,
)
from ..services import linear_install
from ..services.sync import dispatch
from ..services.sync.registry import get_provider

logger = logging.getLogger(__name__)

sync_repo_router = APIRouter()

_RESYNC_CAP = 2000   # bound the manual fan-out; log if a repo exceeds it


def _provider_token(db: Session, workspace_id, provider: str):
    """The outbound token for a provider (P2: Linear; P5 adds Jira)."""
    if provider == "linear":
        return linear_install.access_token(db, workspace_id)
    return None


def _repo_or_404(owner: str, repo: str, db: Session, current_user: User) -> Repository:
    repository = (db.query(Repository)
                  .join(User, Repository.owner_id == User.id)
                  .filter(User.username == owner, Repository.name == repo)
                  .first())
    if not repository:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")
    ensure_repo_access(repository, current_user, db)
    return repository


def _repo_owner_or_403(owner: str, repo: str, db: Session, current_user: User) -> Repository:
    repository = _repo_or_404(owner, repo, db, current_user)
    if repository.owner_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Repository owner only")
    return repository


def _out(m: ProjectSyncMapping) -> SyncMappingOut:
    return SyncMappingOut(
        id=str(m.id), provider=m.provider, external_project_id=m.external_project_id,
        external_project_name=m.external_project_name, status_map=m.status_map or {},
        priority_map=m.priority_map or {}, label_map=m.label_map or {},
        direction=m.direction, auto_close_policy=m.auto_close_policy, enabled=m.enabled)


def _validate(provider: str, data: SyncMappingIn) -> None:
    if provider not in SYNC_PROVIDERS:
        raise HTTPException(400, f"unknown provider {provider!r}")
    if data.direction not in MAPPING_DIRECTIONS:
        raise HTTPException(400, f"invalid direction {data.direction!r}")
    if data.auto_close_policy not in AUTO_CLOSE_POLICIES:
        raise HTTPException(400, f"invalid auto_close_policy {data.auto_close_policy!r}")


@sync_repo_router.get("", response_model=list[SyncMappingOut])
async def list_sync_mappings(owner: str, repo: str, db: Session = Depends(get_db),
                             current_user: User = Depends(get_current_user)):
    """All external-tracker mappings configured for this repo."""
    repository = _repo_or_404(owner, repo, db, current_user)
    rows = (db.query(ProjectSyncMapping)
            .filter(ProjectSyncMapping.repository_id == repository.id).all())
    return [_out(m) for m in rows]


@sync_repo_router.get("/{provider}/projects", response_model=list[ExternalProjectOut])
async def list_provider_projects(owner: str, repo: str, provider: str,
                                 db: Session = Depends(get_db),
                                 current_user: User = Depends(get_current_user)):
    """External projects/teams the repo's workspace can see — the mapping picker."""
    if provider not in SYNC_PROVIDERS:
        raise HTTPException(400, f"unknown provider {provider!r}")
    repository = _repo_or_404(owner, repo, db, current_user)
    token = _provider_token(db, repository.workspace_id, provider)
    if not token:
        raise HTTPException(400, f"{provider} is not connected for this repo's workspace")
    return [ExternalProjectOut(id=p.id, name=p.name, key=p.key)
            for p in get_provider(provider).list_projects(token)]


@sync_repo_router.get("/{provider}/projects/{project_id}/states",
                      response_model=list[ExternalStateOut])
async def list_provider_states(owner: str, repo: str, provider: str, project_id: str,
                               db: Session = Depends(get_db),
                               current_user: User = Depends(get_current_user)):
    """Workflow states of one external project — the atlas↔external status_map options."""
    if provider not in SYNC_PROVIDERS:
        raise HTTPException(400, f"unknown provider {provider!r}")
    repository = _repo_or_404(owner, repo, db, current_user)
    token = _provider_token(db, repository.workspace_id, provider)
    if not token:
        raise HTTPException(400, f"{provider} is not connected for this repo's workspace")
    return [ExternalStateOut(id=s.id, name=s.name, type=s.type)
            for s in get_provider(provider).list_states(token, project_id)]


@sync_repo_router.put("/{provider}", response_model=SyncMappingOut)
async def upsert_sync_mapping(owner: str, repo: str, provider: str, data: SyncMappingIn,
                              db: Session = Depends(get_db),
                              current_user: User = Depends(get_current_user)):
    """Create or update the mapping for (repo, provider) — owner only."""
    _validate(provider, data)
    repository = _repo_owner_or_403(owner, repo, db, current_user)
    if not repository.workspace_id:
        raise HTTPException(400, "repository is not in a workspace")
    row = (db.query(ProjectSyncMapping)
           .filter(ProjectSyncMapping.repository_id == repository.id,
                   ProjectSyncMapping.provider == provider).first())
    if row is None:
        row = ProjectSyncMapping(workspace_id=repository.workspace_id,
                                 repository_id=repository.id, provider=provider,
                                 external_project_id=data.external_project_id)
        db.add(row)
    row.external_project_id = data.external_project_id
    row.external_project_name = data.external_project_name
    row.status_map = data.status_map or {}
    row.priority_map = data.priority_map or {}
    row.label_map = data.label_map or {}
    row.direction = data.direction
    row.auto_close_policy = data.auto_close_policy
    row.enabled = data.enabled
    db.commit()
    db.refresh(row)
    return _out(row)


@sync_repo_router.delete("/{provider}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_sync_mapping(owner: str, repo: str, provider: str,
                              db: Session = Depends(get_db),
                              current_user: User = Depends(get_current_user)):
    """Remove the mapping for (repo, provider) — owner only. (Existing IssueSyncLinks are
    left intact so a re-map reuses them.)"""
    repository = _repo_owner_or_403(owner, repo, db, current_user)
    row = (db.query(ProjectSyncMapping)
           .filter(ProjectSyncMapping.repository_id == repository.id,
                   ProjectSyncMapping.provider == provider).first())
    if row is not None:
        db.delete(row)
        db.commit()


@sync_repo_router.post("/{provider}/resync", response_model=ResyncResult)
async def resync(owner: str, repo: str, provider: str, issue_number: int | None = None,
                 db: Session = Depends(get_db),
                 current_user: User = Depends(get_current_user)):
    """Manually re-enqueue outbound pushes — the durability escape hatch. Optionally scope
    to a single ``issue_number``; otherwise re-pushes every issue in the repo (capped)."""
    if provider not in SYNC_PROVIDERS:
        raise HTTPException(400, f"unknown provider {provider!r}")
    repository = _repo_owner_or_403(owner, repo, db, current_user)
    mapping = (db.query(ProjectSyncMapping)
               .filter(ProjectSyncMapping.repository_id == repository.id,
                       ProjectSyncMapping.provider == provider).first())
    if mapping is None or not mapping.enabled:
        raise HTTPException(400, "no enabled mapping for this repo/provider")

    q = db.query(Issue.id).filter(Issue.repository_id == repository.id)
    if issue_number is not None:
        q = q.filter(Issue.number == issue_number)
    ids = [row[0] for row in q.limit(_RESYNC_CAP + 1).all()]
    truncated = len(ids) > _RESYNC_CAP
    ids = ids[:_RESYNC_CAP]
    for iid in ids:
        dispatch.push_issue(iid)
    if truncated:
        logger.warning("resync %s/%s: capped at %s issues", owner, repo, _RESYNC_CAP)
    return ResyncResult(enqueued=len(ids), truncated=truncated)
