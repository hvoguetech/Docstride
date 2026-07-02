"""Tech Stack Profile API (docs/architecture-artifact-plan.md §6.2).

Two scopes, two routers:
  - workspace_router (/workspaces/{slug}/tech-stack): the shared default palette.
    Read+write are workspace-owner only (mirrors workspace_llm).
  - repo_router (/repos/{owner}/{repo}/tech-stack): the repo override + the
    RESOLVED palette (workspace default + this repo's add/exclude). The resolved
    GET is available to anyone with repo access — it's what the Architect/agents
    consume; writes are repo-owner only.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..core.access import ensure_repo_access
from ..core.database import get_db
from ..middleware.auth import get_current_user
from ..models.repository import Repository
from ..models.user import User
from ..models.workspace import Workspace
from ..schemas.tech_stack import (
    ExtractRequest, ProposeRequest, RepoOverride, ResolvedPalette, TechStackFragment,
)
from ..services import tech_stack as ts

workspace_router = APIRouter()
repo_router = APIRouter()


# ── helpers ──────────────────────────────────────────────────────────────────

def _ws_owner_or_403(slug: str, db: Session, current_user: User) -> Workspace:
    ws = db.query(Workspace).filter(Workspace.slug == slug).first()
    if not ws:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    if ws.owner_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Workspace owner only")
    return ws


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


def _fragment_response(fragment: dict) -> ResolvedPalette:
    return ResolvedPalette(
        providers={p: {"services": (e or {}).get("services", [])}
                   for p, e in (fragment.get("providers") or {}).items()},
        capabilities={c: list(v or []) for c, v in (fragment.get("capabilities") or {}).items()},
        stacks={cat: list(v or []) for cat, v in (fragment.get("stacks") or {}).items()},
        palette=sorted(ts.palette(fragment)),
        suggested_capabilities=list(ts.SUGGESTED_CAPABILITIES),
        catalog=ts.PROVIDER_CATALOG,
        stack_catalog=ts.STACK_CATALOG,
    )


# ── workspace scope ────────────────────────────────────────────────────────────

@workspace_router.get("", response_model=ResolvedPalette)
async def get_workspace_profile(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """The workspace's default palette fragment (owner only)."""
    ws = _ws_owner_or_403(slug, db, current_user)
    row = ts.get_workspace_profile(db, ws.id)
    return _fragment_response(row.data if row else ts.empty_fragment())


@workspace_router.put("", response_model=ResolvedPalette)
async def put_workspace_profile(
    slug: str,
    fragment: TechStackFragment,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Replace the workspace default palette (owner only). Capabilities are auto-derived
    from the selected services via the catalog — the client only sends providers/services."""
    ws = _ws_owner_or_403(slug, db, current_user)
    row = ts.upsert_workspace_profile(db, ws.id, ts.with_derived_capabilities(fragment.to_data()))
    db.commit()
    return _fragment_response(row.data)


@workspace_router.post("/propose", response_model=ResolvedPalette)
async def propose_workspace_profile(
    slug: str,
    body: ProposeRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Agent-proposes path: infer a palette fragment from a free-text description.
    Advisory — NOT saved; the owner reviews/edits then PUTs it."""
    ws = _ws_owner_or_403(slug, db, current_user)
    return _fragment_response(ts.with_derived_capabilities(ts.propose_fragment(db, ws.id, body.description)))


@workspace_router.post("/extract", response_model=ResolvedPalette)
async def extract_workspace_profile(
    slug: str,
    body: ExtractRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Extract-from-code path: infer providers + application stacks from a GitHub repo's
    dependency manifests (via the connected App), mapped to the catalogs. Advisory — NOT
    saved; the owner reviews/edits then PUTs it."""
    ws = _ws_owner_or_403(slug, db, current_user)
    frag = ts.extract_from_repo(db, ws.id, body.owner.strip(), body.repo.strip())
    return _fragment_response(ts.with_derived_capabilities(frag))


# ── repo scope ─────────────────────────────────────────────────────────────────

@repo_router.get("", response_model=ResolvedPalette)
async def get_resolved_palette(
    owner: str, repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """The RESOLVED palette for this repo (workspace default + repo override).

    Available to anyone with repo access — this is the consumption endpoint."""
    repository = _repo_or_404(owner, repo, db, current_user)
    return _fragment_response(ts.resolve_for_repository(db, repository))


@repo_router.get("/override", response_model=RepoOverride)
async def get_repo_override(
    owner: str, repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """This repo's raw override ({add, exclude}), for editing (owner only)."""
    repository = _repo_owner_or_403(owner, repo, db, current_user)
    row = ts.get_repo_override(db, repository.id)
    data = row.data if row else {}
    return RepoOverride(**data) if data else RepoOverride()


@repo_router.put("/override", response_model=ResolvedPalette)
async def put_repo_override(
    owner: str, repo: str,
    override: RepoOverride,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Set this repo's add/exclude override (owner only); returns the resolved palette.
    The 'add' fragment's capabilities are auto-derived from its services (catalog)."""
    repository = _repo_owner_or_403(owner, repo, db, current_user)
    ov = override.to_data()
    ov["add"] = ts.with_derived_capabilities(ov.get("add"))
    ts.upsert_repo_override(db, repository.id, ov)
    db.commit()
    return _fragment_response(ts.resolve_for_repository(db, repository))
