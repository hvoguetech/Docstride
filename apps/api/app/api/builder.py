"""Builder mode — attach an existing GitHub repo, scan it, provision a preview (atlas #302).

Flag-gated (``BUILDER_ATTACH_REPO_ENABLED``, off by default) — a NEW, isolated surface that touches
no existing routing and nothing the spec workflow reads/writes. Endpoints:

- ``POST /builder/scan``    — scan any GitHub repo → run recipe (stateless; public repos need no token)
- ``POST /builder/connect`` — scan our repo's GitHub coords + persist a ConnectedRepo (confirm gate)
- ``POST /builder/preview`` — provision a live preview from the connected repo's recipe (#305)
"""

from __future__ import annotations

import json
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session, joinedload

from ..core.access import listable_repo_ids_for_user, workspace_roles
from ..models.workspace import Workspace
from ..core.config import settings
from ..core.crypto import decrypt_secret, encrypt_secret
from ..core.database import get_db
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..models.connected_repo import ConnectedRepo
from ..models.document import Document, ContextStatus
from ..models.repository import Repository
from ..models.user import User
from ..services import github_scan
from .documents import get_repository_or_404


def _stored_env(cr: Optional[ConnectedRepo]) -> dict:
    """Decrypt a ConnectedRepo's user-supplied env ({KEY: value}); {} if none/undecryptable."""
    if not cr or not cr.env_values_enc:
        return {}
    try:
        return json.loads(decrypt_secret(cr.env_values_enc) or "{}")
    except Exception:
        return {}

router = APIRouter()


def _require_enabled() -> None:
    if not settings.BUILDER_ATTACH_REPO_ENABLED:
        raise HTTPException(status_code=404, detail="builder attach-repo mode is not enabled")


def _installation_token(db: Session, repository) -> Optional[str]:
    """Mint a scoped GitHub App installation token for the repo's workspace (#306). None for
    public repos / no install → clone/scan proceeds unauthenticated."""
    if not getattr(repository, "workspace_id", None):
        return None
    try:
        from ..services import github_install
        return github_install.installation_token(db, repository.workspace_id)
    except Exception:
        return None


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


def _scan_and_upsert(db: Session, repository, gh_owner: str, gh_repo: str,
                     branch: Optional[str]) -> dict:
    """Scan gh_owner/gh_repo (token if available) + upsert the ConnectedRepo. Shared by connect/attach."""
    token = _installation_token(db, repository)  # None for public repos → unauthenticated scan
    branch = branch or getattr(repository, "github_default_branch", None)

    from ..services import repo_scan
    files = github_scan.fetch_files(gh_owner, gh_repo, branch=branch, token=token)
    recipe = repo_scan.detect_recipe(files)
    # #304 LLM gap-fill: when the deterministic detector is low-confidence, let the workspace LLM
    # complete the recipe from the file tree + configs. Best-effort — deterministic recipe stands.
    if recipe.confidence < 0.6:
        try:
            from ..services import recipe_llm, ai_stage_resolver
            creds = ai_stage_resolver.effective_creds_for_repository(db, repository, "builder")
            if creds and getattr(creds, "api_key", None):
                recipe = recipe_llm.refine(files, recipe, api_key=creds.api_key,
                                           model=getattr(creds, "model", None))
        except Exception:
            pass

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
            "confidence": recipe.confidence, "notes": recipe.notes,
            "github_full_name": cr.github_full_name}


@router.get("/installed-repos")
def installed_repos(owner: str, repo: str, db: Session = Depends(get_db),
                    current_user: User = Depends(get_current_user)):
    """List the GitHub repos this project's workspace App install can access — the attach picker's
    source. ``installed=false`` (empty) when there's no install → the UI offers paste-a-URL instead."""
    _require_enabled()
    repository = get_repository_or_404(owner, repo, db, current_user)
    token = _installation_token(db, repository)
    if not token:
        return {"installed": False, "repos": []}
    from ..services.connectors import github_api
    raw = github_api.list_installation_repositories(token, limit=300)
    repos = [{"full_name": r.get("full_name"), "private": bool(r.get("private")),
              "default_branch": r.get("default_branch"), "html_url": r.get("html_url")}
             for r in raw if r.get("full_name")]
    return {"installed": True, "repos": repos}


@router.post("/connect")
def connect(body: ConnectRequest, db: Session = Depends(get_db),
            current_user: User = Depends(get_current_user)):
    """Scan the repo's *already-linked* GitHub coords + upsert a ConnectedRepo."""
    _require_enabled()
    repository = get_repository_or_404(body.owner, body.repo, db, current_user)
    coords = _github_coords(repository)
    if not coords:
        raise HTTPException(status_code=400, detail="repository has no GitHub coordinates to scan")
    return _scan_and_upsert(db, repository, coords[0], coords[1], body.branch)


class AttachRequest(BaseModel):
    owner: str                 # our project coords
    repo: str
    github_full_name: str      # the GitHub repo to attach — "gh_owner/gh_repo" (or a github.com URL)
    branch: Optional[str] = None


@router.post("/attach")
def attach(body: AttachRequest, db: Session = Depends(get_db),
           current_user: User = Depends(get_current_user)):
    """Attach a chosen GitHub repo to this project (set its coords), then scan + upsert. The picker
    (installed repos) and paste-a-URL both land here."""
    _require_enabled()
    repository = get_repository_or_404(body.owner, body.repo, db, current_user)

    full = body.github_full_name.strip()
    if "github.com/" in full:  # accept a pasted URL
        full = full.split("github.com/", 1)[1].rstrip("/")
        if full.endswith(".git"):
            full = full[:-4]
    parts = [p for p in full.split("/") if p]
    if len(parts) < 2:
        raise HTTPException(status_code=400, detail="github_full_name must be 'owner/repo' or a GitHub URL")
    gh_owner, gh_repo = parts[0], parts[1]

    repository.github_owner = gh_owner
    repository.github_repo = gh_repo
    repository.github_url = f"https://github.com/{gh_owner}/{gh_repo}"
    if body.branch:
        repository.github_default_branch = body.branch
    db.flush()
    return _scan_and_upsert(db, repository, gh_owner, gh_repo, body.branch)


class EnvRequest(BaseModel):
    owner: str
    repo: str
    values: dict = {}          # {KEY: value}; a null/empty value deletes that key


@router.get("/env")
def get_env(owner: str, repo: str, db: Session = Depends(get_db),
            current_user: User = Depends(get_current_user)):
    """Which env keys are set for this repo's preview (names only — values are never returned)."""
    _require_enabled()
    repository = get_repository_or_404(owner, repo, db, current_user)
    cr = db.query(ConnectedRepo).filter(ConnectedRepo.repository_id == repository.id).first()
    return {"keys": sorted(_stored_env(cr).keys())}


@router.post("/env")
def set_env(body: EnvRequest, db: Session = Depends(get_db),
            current_user: User = Depends(get_current_user)):
    """Set/merge the user-supplied env/secrets injected into the preview (#302 P2). Stored
    Fernet-encrypted; merges with existing (empty value deletes a key). Returns the key names only."""
    _require_enabled()
    repository = get_repository_or_404(body.owner, body.repo, db, current_user)
    cr = db.query(ConnectedRepo).filter(ConnectedRepo.repository_id == repository.id).first()
    if cr is None:
        raise HTTPException(status_code=400, detail="connect the repo first")
    current = _stored_env(cr)
    for k, v in (body.values or {}).items():
        if v is None or str(v) == "":
            current.pop(str(k), None)
        else:
            current[str(k)] = str(v)
    cr.env_values_enc = encrypt_secret(json.dumps(current)) if current else None
    db.commit()
    return {"keys": sorted(current.keys())}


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

    from ..services import freestyle_client, preview_provisioning
    # #308 warm-VM reuse: if a previously-provisioned VM is still alive, reuse it (our plan has no
    # snapshots → cold re-provision is a minutes-long clone+install).
    if cr.active_vm_id:
        alive = freestyle_client.preview_alive(cr.active_vm_id)
        if alive and alive.get("alive") and alive.get("preview_url"):
            return {"preview_url": alive["preview_url"], "connected_repo_id": str(cr.id), "reused": True}

    result = preview_provisioning.provision_preview(
        db, repository, spec_name=f"builder-{repository.name}", run_recipe=cr.run_recipe,
        git_token=_installation_token(db, repository),  # private-repo clone (#306)
        extra_env=_stored_env(cr))                       # user-supplied secrets (#302 P2)

    if result.get("freestyle_env_id"):
        cr.active_vm_id = result["freestyle_env_id"]
        db.commit()
    if not result.get("preview_url"):
        raise HTTPException(status_code=502, detail=result.get("reason") or "preview provisioning failed")
    return {"preview_url": result["preview_url"], "connected_repo_id": str(cr.id),
            "neon_branch_id": result.get("neon_branch_id"), "reused": False}


class PromoteRequest(BaseModel):
    owner: str
    repo: str
    branch: Optional[str] = None
    title: Optional[str] = None


@router.post("/promote")
def promote(body: PromoteRequest, db: Session = Depends(get_db),
            current_user: User = Depends(get_current_user)):
    """Promote the live preview: push a branch from the VM, then open a GitHub PR (#306).
    Human-gated (this is a release action)."""
    _require_enabled()
    repository = get_repository_or_404(body.owner, body.repo, db, current_user)
    cr = db.query(ConnectedRepo).filter(ConnectedRepo.repository_id == repository.id).first()
    if cr is None or not cr.active_vm_id:
        raise HTTPException(status_code=400, detail="no live preview to promote (build one first)")
    coords = _github_coords(repository)
    if not coords:
        raise HTTPException(status_code=400, detail="repository has no GitHub coordinates")
    gh_owner, gh_repo = coords

    token = _installation_token(db, repository)
    branch = body.branch or f"builder/{str(cr.id)[:8]}"
    title = body.title or f"Builder preview changes for {gh_owner}/{gh_repo}"

    from ..services import freestyle_client
    pushed = freestyle_client.promote(cr.active_vm_id, branch=branch,
                                      message=title, git_token=token)
    if pushed is None:
        raise HTTPException(status_code=502, detail="push from preview failed")

    pr_url = None
    if token:
        from ..services.connectors import github_api
        base = cr.default_branch or getattr(repository, "github_default_branch", None) or "main"
        pr = github_api.create_pull_request(token, gh_owner, gh_repo, head=branch, base=base,
                                            title=title, body="Opened from the builder live preview.")
        pr_url = (pr or {}).get("html_url")
    return {"pushed": True, "branch": branch, "pr_url": pr_url}


@router.get("/specs")
async def builder_specs(
    limit: int = Query(300, ge=1, le=1000),
    workspace: Optional[str] = Query(None, description="workspace slug → also include its repo-less specs"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Every spec the user can see — powers the Builder's category-grouped spec switcher (which
    replaces the project dropdown). Each row carries its project (owner/repo — null for a repo-less
    workspace spec) and category {slug, name} so the client can group by category and, on select, bind
    the active doc (+ its project when repo-bound). Not gated by BUILDER_ATTACH_REPO_ENABLED — plain
    read data.

    Includes BOTH repo-bound specs (across every visible project) AND, for ``workspace``, that
    workspace's repo-less (workspace-level / product-centric) specs — which are first-class but were
    invisible here because the query inner-joined Repository, so a /spec from a workspace chat created
    a spec that never appeared in the switcher (atlas)."""
    specs: list[dict] = []

    def _readiness(d):
        return d.readiness.value if hasattr(d.readiness, "value") else d.readiness

    # Repo-bound specs across every project the user can see.
    visible_ids = listable_repo_ids_for_user(db, current_user)
    if visible_ids:
        rows = (
            db.query(Document, Repository.name, User.username)
            .join(Repository, Repository.id == Document.repository_id)
            .join(User, User.id == Repository.owner_id)
            .options(joinedload(Document.category), joinedload(Document.product))
            .filter(
                Document.repository_id.in_(visible_ids),
                Document.context_status == ContextStatus.active,
            )
            .order_by(Document.updated_at.desc())
            .limit(limit)
            .all()
        )
        for d, repo_name, owner_username in rows:
            cat = d.category
            specs.append({
                "id": str(d.id), "title": d.title, "readiness": _readiness(d),
                "owner": owner_username, "repo": repo_name,
                "category": {"slug": cat.slug, "name": cat.name} if cat else None,
                "product": {"id": str(d.product.id), "name": d.product.name} if d.product else None,
                "scaffold_generated": d.scaffold_generated,   # product-scaffold doc → hidden in the rail by default
                "updated_at": d.updated_at.isoformat() if d.updated_at else None,
            })

    # Repo-less workspace specs for the active workspace (member-gated).
    if workspace:
        ws = db.query(Workspace).filter(Workspace.slug == workspace).first()
        if ws is not None and (ws.owner_id == current_user.id
                               or bool(workspace_roles(db, current_user, ws))):
            wrows = (
                db.query(Document)
                .options(joinedload(Document.category), joinedload(Document.product))
                .filter(
                    Document.workspace_id == ws.id,
                    Document.repository_id.is_(None),
                    Document.context_status == ContextStatus.active,
                )
                .order_by(Document.updated_at.desc())
                .limit(limit)
                .all()
            )
            for d in wrows:
                cat = d.category
                specs.append({
                    "id": str(d.id), "title": d.title, "readiness": _readiness(d),
                    "owner": None, "repo": None,
                    "category": {"slug": cat.slug, "name": cat.name} if cat else None,
                    "product": {"id": str(d.product.id), "name": d.product.name} if d.product else None,
                    "scaffold_generated": d.scaffold_generated,   # product-scaffold doc → hidden in the rail by default
                    "updated_at": d.updated_at.isoformat() if d.updated_at else None,
                })

    # Merge → newest first → cap.
    specs.sort(key=lambda x: x.get("updated_at") or "", reverse=True)
    return {"specs": specs[:limit]}


@router.get("/documents")
async def builder_documents(
    limit: int = Query(500, ge=1, le=2000),
    workspace: Optional[str] = Query(None, description="workspace slug → also include its repo-less docs"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Every document the user can access — the reference-doc (@ / +) picker. Includes repo-bound docs
    (across visible projects) and, for ``workspace``, that workspace's repo-less (workspace-level /
    product) docs — otherwise a workspace/product doc couldn't be @-referenced as grounding (same
    repo-join exclusion that hid repo-less specs from the switcher, atlas). Each row carries its
    project (owner/repo — null for a repo-less doc) + product_id for product-first grouping. Ungated
    read data."""
    documents: list[dict] = []

    visible_ids = listable_repo_ids_for_user(db, current_user)
    if visible_ids:
        rows = (
            db.query(Document.id, Document.title, Document.product_id, Repository.name, User.username)
            .join(Repository, Repository.id == Document.repository_id)
            .join(User, User.id == Repository.owner_id)
            .filter(
                Document.repository_id.in_(visible_ids),
                Document.context_status == ContextStatus.active,
            )
            .order_by(Document.updated_at.desc())
            .limit(limit)
            .all()
        )
        documents.extend(
            {"id": str(i), "title": t or "Untitled", "owner": o, "repo": rn,
             "product_id": str(pid) if pid else None}
            for i, t, pid, rn, o in rows
        )

    if workspace:
        ws = db.query(Workspace).filter(Workspace.slug == workspace).first()
        if ws is not None and (ws.owner_id == current_user.id
                               or bool(workspace_roles(db, current_user, ws))):
            wrows = (
                db.query(Document.id, Document.title, Document.product_id)
                .filter(
                    Document.workspace_id == ws.id,
                    Document.repository_id.is_(None),
                    Document.context_status == ContextStatus.active,
                )
                .order_by(Document.updated_at.desc())
                .limit(limit)
                .all()
            )
            documents.extend(
                {"id": str(i), "title": t or "Untitled", "owner": None, "repo": None,
                 "product_id": str(pid) if pid else None}
                for i, t, pid in wrows
            )

    return {"documents": documents[:limit]}
