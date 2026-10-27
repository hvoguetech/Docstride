"""Workspace skills API — a per-workspace 'directory' of reusable agent capabilities.

Reads are open to anyone with access (agents included — they discover skills on demand via
the MCP). Create/edit/delete is **human + workspace-owner only** (accountability model).

The DB is the source of truth. The bundle materializes active skills as a single gzipped tar
at the exact key the runner orchestrator reads — ``workspaces/<workspace_id>/skills.tar.gz``,
whose root entries are ``<skill-slug>/SKILL.md`` — so the orchestrator extracts it straight
into the sandbox's ``~/.claude/skills`` at boot with zero orchestrator changes. Requires the
workspace's object storage to be the SAME bucket the orchestrator uses.
"""

from __future__ import annotations

import gzip
import io
import re
import tarfile
import time
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..core.access import ensure_repo_access
from ..core.crypto import decrypt_secret
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..models.user import User
from ..models.workspace import Workspace
from ..models.repository import Repository
from ..models.skill import Skill, render_skill_md
from ..services.object_store import make_s3_blob_store
from ..schemas.skill import (
    SkillSummary, SkillResponse, SkillCreate, SkillUpdate, SkillBundleResponse,
)
from ..core.actors import acts_as_agent

skills_repo_router = APIRouter()   # read-only, repo-scoped (MCP/agents)
skills_ws_router = APIRouter()     # manage + bundle, workspace-scoped


def _slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").strip().lower()).strip("-")
    return s or "skill"


def _require_human(u: User) -> None:
    if acts_as_agent(u):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Accountability action: only a human can manage skills")


def _ws_or_404(slug: str, db: Session) -> Workspace:
    ws = db.query(Workspace).filter(Workspace.slug == slug).first()
    if not ws:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    return ws


def _require_owner(ws: Workspace, u: User) -> None:
    if ws.owner_id != u.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only the workspace owner can manage skills")


def _repo_or_404(owner: str, repo: str, db: Session, u: User) -> Repository:
    repository = (
        db.query(Repository).join(User, Repository.owner_id == User.id)
        .filter(User.username == owner, Repository.name == repo).first()
    )
    if not repository:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")
    ensure_repo_access(repository, u, db)
    return repository


def _skill_or_404(db: Session, ws: Workspace, slug: str) -> Skill:
    s = db.query(Skill).filter(Skill.workspace_id == ws.id, Skill.slug == slug).first()
    if not s:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Skill not found")
    return s


def _ws_store(ws: Workspace):
    """The workspace's own object store, or None if S3 isn't configured for it."""
    if not (ws.s3_endpoint_url and ws.s3_bucket and ws.s3_access_key_id and ws.s3_secret_access_key_enc):
        return None
    secret = decrypt_secret(ws.s3_secret_access_key_enc)
    if not secret:
        return None
    try:
        return make_s3_blob_store(
            endpoint=ws.s3_endpoint_url, access_key=ws.s3_access_key_id, secret_key=secret,
            bucket=ws.s3_bucket, region=ws.s3_region, use_ssl=ws.s3_use_ssl, ensure_bucket=False,
        )
    except Exception:
        return None


def _skills_key(ws: Workspace) -> str:
    """The exact key the runner orchestrator reads (workspaceSkillsKey in the orchestrator):
    a gzipped tar of skill dirs, extracted into ~/.claude/skills. Keyed by workspace id."""
    return f"workspaces/{ws.id}/skills.tar.gz"


def _build_skills_tar(rows: list[Skill]) -> bytes:
    """Gzipped tar whose root entries are '<slug>/SKILL.md' — extracts cleanly into
    ~/.claude/skills. Deterministic (fixed mtime) so identical skills produce a stable blob."""
    raw = io.BytesIO()
    # mtime=0 for reproducibility; the orchestrator only cares about content, not timestamps.
    with tarfile.open(fileobj=raw, mode="w") as tar:
        for s in rows:
            data = render_skill_md(s.name, s.description, s.body).encode("utf-8")
            info = tarfile.TarInfo(name=f"{s.slug}/SKILL.md")
            info.size = len(data)
            info.mtime = 0
            info.mode = 0o644
            tar.addfile(info, io.BytesIO(data))
    return gzip.compress(raw.getvalue(), mtime=0)


def _materialize_bundle(ws: Workspace, db: Session, store) -> int:
    """Write the workspace's active skills as skills.tar.gz to the shared bucket. Returns count."""
    rows = db.query(Skill).filter(Skill.workspace_id == ws.id, Skill.is_active.is_(True)).all()
    store.put_bytes(_skills_key(ws), _build_skills_tar(rows), content_type="application/gzip")
    return len(rows)


def _refresh_bundle_best_effort(ws: Workspace, db: Session) -> None:
    """Keep the bucket tarball in sync after a mutation. Never fails the request — if no
    storage is configured, the explicit POST /bundle surfaces that instead."""
    store = _ws_store(ws)
    if store is None:
        return
    try:
        _materialize_bundle(ws, db, store)
    except Exception:
        pass


# ── repo-scoped reads (what the MCP / agents call) ──────────────────────────────

@skills_repo_router.get("", response_model=list[SkillSummary])
async def list_repo_skills(owner: str, repo: str,
                           db: Session = Depends(get_db),
                           current_user: User = Depends(get_current_user_or_api_key)):
    """Active skills available to this repo (its workspace's skills). Names + when-to-use only."""
    repository = _repo_or_404(owner, repo, db, current_user)
    if not repository.workspace_id:
        return []
    rows = (db.query(Skill)
            .filter(Skill.workspace_id == repository.workspace_id, Skill.is_active.is_(True))
            .order_by(Skill.name.asc()).all())
    return [SkillSummary.model_validate(s) for s in rows]


@skills_repo_router.get("/{slug}", response_model=SkillResponse)
async def get_repo_skill(owner: str, repo: str, slug: str,
                         db: Session = Depends(get_db),
                         current_user: User = Depends(get_current_user_or_api_key)):
    """Full skill body (SKILL.md content) — the agent pulls this on demand."""
    repository = _repo_or_404(owner, repo, db, current_user)
    if not repository.workspace_id:
        raise HTTPException(status_code=404, detail="Skill not found")
    s = (db.query(Skill)
         .filter(Skill.workspace_id == repository.workspace_id, Skill.slug == slug,
                 Skill.is_active.is_(True)).first())
    if not s:
        raise HTTPException(status_code=404, detail="Skill not found")
    return SkillResponse.model_validate(s)


# ── workspace-scoped management ────────────────────────────────────────────────

@skills_ws_router.get("", response_model=list[SkillSummary])
async def list_ws_skills(slug: str, db: Session = Depends(get_db),
                         current_user: User = Depends(get_current_user_or_api_key)):
    ws = _ws_or_404(slug, db)
    rows = db.query(Skill).filter(Skill.workspace_id == ws.id).order_by(Skill.name.asc()).all()
    return [SkillSummary.model_validate(s) for s in rows]


# ── bundle: materialize skills to the workspace bucket for agent hydration ──────
# Defined BEFORE /{skill_slug} so 'bundle' isn't captured as a skill slug.

@skills_ws_router.post("/bundle", response_model=SkillBundleResponse)
async def publish_bundle(slug: str, db: Session = Depends(get_db),
                         current_user: User = Depends(get_current_user)):
    """Materialize active skills as skills.tar.gz at workspaces/<wsId>/skills.tar.gz in the
    shared bucket — exactly where the runner orchestrator reads it. Human + owner only."""
    _require_human(current_user)
    ws = _ws_or_404(slug, db)
    _require_owner(ws, current_user)
    store = _ws_store(ws)
    if store is None:
        raise HTTPException(status_code=422,
                            detail="No object storage configured for this workspace (Settings → Storage)")
    count = _materialize_bundle(ws, db, store)
    return SkillBundleResponse(workspace=ws.slug, key=_skills_key(ws),
                               storage_configured=True, skill_count=count)


@skills_ws_router.get("/bundle", response_model=SkillBundleResponse)
async def get_bundle(slug: str, db: Session = Depends(get_db),
                     current_user: User = Depends(get_current_user_or_api_key)):
    """Report the workspace's skills.tar.gz location (+ a presigned download URL when storage
    is configured). The orchestrator reads the key directly from the shared bucket; this is
    mainly for debugging / non-orchestrator clients."""
    ws = _ws_or_404(slug, db)
    store = _ws_store(ws)
    key = _skills_key(ws)
    count = db.query(Skill).filter(Skill.workspace_id == ws.id, Skill.is_active.is_(True)).count()
    url = None
    if store is not None:
        try:
            url = store.presign_get(key, download_name="skills.tar.gz")
        except Exception:
            url = None
    return SkillBundleResponse(workspace=ws.slug, key=key, storage_configured=store is not None,
                               skill_count=count, download_url=url)


@skills_ws_router.post("/install-defaults")
async def install_default_skills(slug: str, db: Session = Depends(get_db),
                                 current_user: User = Depends(get_current_user)):
    """Install/refresh the product's must-have skills (agent loop, accountability, specs/ACs,
    context, PR linking) into this workspace. Human + owner only. Idempotent; refreshes the
    bucket bundle when storage is configured."""
    _require_human(current_user)
    ws = _ws_or_404(slug, db)
    _require_owner(ws, current_user)
    from ..services import must_have_skills
    summary = must_have_skills.install(db, ws, created_by_id=current_user.id)
    _refresh_bundle_best_effort(ws, db)
    return summary


@skills_ws_router.get("/{skill_slug}", response_model=SkillResponse)
async def get_ws_skill(slug: str, skill_slug: str, db: Session = Depends(get_db),
                       current_user: User = Depends(get_current_user_or_api_key)):
    ws = _ws_or_404(slug, db)
    return SkillResponse.model_validate(_skill_or_404(db, ws, skill_slug))


@skills_ws_router.post("", response_model=SkillResponse, status_code=status.HTTP_201_CREATED)
async def create_skill(slug: str, body: SkillCreate, db: Session = Depends(get_db),
                       current_user: User = Depends(get_current_user)):
    _require_human(current_user)
    ws = _ws_or_404(slug, db)
    _require_owner(ws, current_user)
    skill_slug = _slugify(body.slug or body.name)
    if db.query(Skill).filter(Skill.workspace_id == ws.id, Skill.slug == skill_slug).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail=f"A skill with slug '{skill_slug}' already exists")
    s = Skill(workspace_id=ws.id, slug=skill_slug, name=body.name, description=body.description,
              body=body.body or "", is_active=body.is_active, created_by_id=current_user.id)
    db.add(s); db.commit(); db.refresh(s)
    _refresh_bundle_best_effort(ws, db)
    return SkillResponse.model_validate(s)


@skills_ws_router.patch("/{skill_slug}", response_model=SkillResponse)
async def update_skill(slug: str, skill_slug: str, body: SkillUpdate,
                       db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    _require_human(current_user)
    ws = _ws_or_404(slug, db)
    _require_owner(ws, current_user)
    s = _skill_or_404(db, ws, skill_slug)
    data = body.model_dump(exclude_unset=True)
    for f, v in data.items():
        setattr(s, f, v)
    if data:
        s.version = (s.version or 1) + 1
    db.commit(); db.refresh(s)
    _refresh_bundle_best_effort(ws, db)
    return SkillResponse.model_validate(s)


@skills_ws_router.delete("/{skill_slug}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_skill(slug: str, skill_slug: str, db: Session = Depends(get_db),
                       current_user: User = Depends(get_current_user)):
    _require_human(current_user)
    ws = _ws_or_404(slug, db)
    _require_owner(ws, current_user)
    s = _skill_or_404(db, ws, skill_slug)
    db.delete(s); db.commit()
    # Rebuild the bucket tarball so the removed skill drops out of agent hydration.
    _refresh_bundle_best_effort(ws, db)
    return
