"""GitHub App install (tokenless) + server-side repo/PR reads + PR webhook sync.

One GitHub App (the workspace's own config if set, else the platform env): a workspace
owner installs it via GitHub's portal, picks repos, and GitHub redirects back with an
``installation_id``. We mint short-lived installation tokens server-side to list repos/PRs
(for issue↔repo linking) and verify ``pull_request`` webhooks to keep linked-PR state fresh.

* ``github_ws_router``      → /workspaces/{slug}/github   (owner-authed: status, creds, repos, prs)
* ``github_repo_router``    → /repos/{owner}/{repo}/github (repo-member-authed: status, pulls, branches)
* ``github_setup_router``   → /github/setup/callback      (GitHub post-install redirect; no user auth)
* ``github_webhook_router`` → /github/webhooks            (GitHub events; HMAC-verified)
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from ..core.config import settings
from ..core.crypto import encrypt_secret
from ..core.database import get_db
from ..core.access import ensure_repo_access
from ..middleware.auth import get_current_user
from ..models.user import User
from ..models.workspace import Workspace
from ..models.repository import Repository
from ..models.linked_pr import LinkedPullRequest
from ..models.github_integration import WorkspaceGitHubConfig, WorkspaceGitHubInstall
from ..schemas.github import (
    GitHubInstallStatus, GitHubCredentialsUpdate, GitHubCredentialsStatus,
    GitHubRepo, GitHubPR, GitHubBranch, GitHubRepoLinkStatus,
)
from ..services import github_install
from ..services.connectors import github_api

logger = logging.getLogger(__name__)

github_ws_router = APIRouter()
github_repo_router = APIRouter()
github_setup_router = APIRouter()
github_webhook_router = APIRouter()


def _ws_owner_or_403(slug: str, db: Session, current_user: User) -> Workspace:
    ws = db.query(Workspace).filter(Workspace.slug == slug).first()
    if not ws:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    if ws.owner_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only the workspace owner can manage GitHub")
    return ws


def _require_token(slug: str, db: Session, current_user: User) -> tuple[Workspace, str]:
    """Owner-authed + a live installation token, else 400 with a clear reason."""
    ws = _ws_owner_or_403(slug, db, current_user)
    if github_install.get_install(db, ws.id) is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="GitHub App is not installed for this workspace")
    token = github_install.installation_token(db, ws.id)
    if not token:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="Could not mint a GitHub installation token (check App credentials)")
    return ws, token


@github_ws_router.get("", response_model=GitHubInstallStatus)
async def github_status(slug: str, db: Session = Depends(get_db),
                        current_user: User = Depends(get_current_user)):
    """Install state + an "Install GitHub App" URL (owner only)."""
    ws = _ws_owner_or_403(slug, db, current_user)
    install = github_install.get_install(db, ws.id)
    creds = github_install.workspace_credentials(db, ws.id)
    configured = bool(creds["app_id"] and creds["private_key"] and creds["app_slug"])
    install_url = None
    if configured:
        state = github_install.sign_state(ws.id)
        install_url = github_api.install_url(app_slug=creds["app_slug"], state=state)
    return GitHubInstallStatus(
        configured=configured,
        connected=install is not None,
        account_login=install.account_login if install else None,
        account_type=install.account_type if install else None,
        repository_selection=install.repository_selection if install else None,
        install_url=install_url,
    )


@github_ws_router.get("/credentials", response_model=GitHubCredentialsStatus)
async def get_github_credentials(slug: str, db: Session = Depends(get_db),
                                 current_user: User = Depends(get_current_user)):
    """The workspace's GitHub App credential state (owner only; secrets never returned)."""
    ws = _ws_owner_or_403(slug, db, current_user)
    cfg = github_install.get_config(db, ws.id)
    return GitHubCredentialsStatus(
        app_id=cfg.app_id if cfg else None,
        app_slug=cfg.app_slug if cfg else None,
        client_id=cfg.client_id if cfg else None,
        has_client_secret=bool(cfg and cfg.client_secret_enc),
        has_private_key=bool(cfg and cfg.private_key_enc),
        has_webhook_secret=bool(cfg and cfg.webhook_secret_enc),
        using_workspace_config=bool(cfg and (cfg.app_id or cfg.client_id or cfg.private_key_enc
                                             or cfg.client_secret_enc or cfg.webhook_secret_enc)),
    )


@github_ws_router.put("/credentials", response_model=GitHubCredentialsStatus)
async def set_github_credentials(slug: str, data: GitHubCredentialsUpdate,
                                 db: Session = Depends(get_db),
                                 current_user: User = Depends(get_current_user)):
    """Set this workspace's own GitHub App credentials (owner only). Each field: None
    keeps the current value; empty string clears it (falls back to platform env)."""
    ws = _ws_owner_or_403(slug, db, current_user)
    cfg = github_install.get_config(db, ws.id)
    if cfg is None:
        cfg = WorkspaceGitHubConfig(workspace_id=ws.id)
        db.add(cfg)
    if data.app_id is not None:
        cfg.app_id = data.app_id.strip() or None
    if data.app_slug is not None:
        cfg.app_slug = data.app_slug.strip() or None
    if data.client_id is not None:
        cfg.client_id = data.client_id.strip() or None
    if data.client_secret is not None:
        cfg.client_secret_enc = encrypt_secret(data.client_secret) if data.client_secret.strip() else None
    if data.private_key is not None:
        cfg.private_key_enc = encrypt_secret(data.private_key) if data.private_key.strip() else None
    if data.webhook_secret is not None:
        cfg.webhook_secret_enc = encrypt_secret(data.webhook_secret) if data.webhook_secret.strip() else None
    db.commit()
    db.refresh(cfg)
    return GitHubCredentialsStatus(
        app_id=cfg.app_id, app_slug=cfg.app_slug, client_id=cfg.client_id,
        has_client_secret=bool(cfg.client_secret_enc),
        has_private_key=bool(cfg.private_key_enc),
        has_webhook_secret=bool(cfg.webhook_secret_enc),
        using_workspace_config=bool(cfg.app_id or cfg.client_id or cfg.private_key_enc
                                    or cfg.client_secret_enc or cfg.webhook_secret_enc),
    )


@github_ws_router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def github_uninstall(slug: str, db: Session = Depends(get_db),
                           current_user: User = Depends(get_current_user)):
    """Disconnect the GitHub App for this workspace (drops the stored installation).
    Does not revoke the install on GitHub's side — the owner removes it from GitHub too."""
    ws = _ws_owner_or_403(slug, db, current_user)
    install = github_install.get_install(db, ws.id)
    if install:
        github_install.invalidate_token(install.installation_id)
        db.delete(install)
        db.commit()


@github_ws_router.get("/repos", response_model=list[GitHubRepo])
async def github_repos(slug: str, db: Session = Depends(get_db),
                       current_user: User = Depends(get_current_user)):
    """All repositories the installation can see — the picker for issue↔repo linking."""
    ws, token = _require_token(slug, db, current_user)
    out: list[GitHubRepo] = []
    for r in github_api.list_installation_repositories(token):
        owner = (r.get("owner") or {}).get("login") or (r.get("full_name") or "/").split("/")[0]
        out.append(GitHubRepo(
            id=r.get("id"),
            full_name=r.get("full_name"),
            owner=owner,
            name=r.get("name"),
            private=bool(r.get("private")),
            html_url=r.get("html_url"),
            description=r.get("description"),
            default_branch=r.get("default_branch"),
            language=r.get("language"),
        ))
    return out


@github_ws_router.get("/repos/{owner}/{repo}/pulls", response_model=list[GitHubPR])
async def github_pulls(slug: str, owner: str, repo: str, state: str = "open",
                       db: Session = Depends(get_db),
                       current_user: User = Depends(get_current_user)):
    """List PRs for a repo (server-side) — feeds the PR-link picker on an issue."""
    ws, token = _require_token(slug, db, current_user)
    out: list[GitHubPR] = []
    for p in github_api.list_pull_requests(token, owner, repo, state=state):
        out.append(GitHubPR(
            number=p.get("number"),
            title=p.get("title") or "",
            state=p.get("state") or "open",
            html_url=p.get("html_url"),
            author=(p.get("user") or {}).get("login"),
            branch=(p.get("head") or {}).get("ref"),
            base=(p.get("base") or {}).get("ref"),
            draft=bool(p.get("draft")),
            merged_at=p.get("merged_at"),
            created_at=p.get("created_at"),
        ))
    return out


@github_ws_router.get("/repos/{owner}/{repo}/branches", response_model=list[GitHubBranch])
async def github_branches(slug: str, owner: str, repo: str, db: Session = Depends(get_db),
                          current_user: User = Depends(get_current_user)):
    """List branches for a repo (server-side)."""
    ws, token = _require_token(slug, db, current_user)
    return [GitHubBranch(name=b.get("name"), sha=(b.get("commit") or {}).get("sha"),
                         protected=bool(b.get("protected")))
            for b in github_api.list_branches(token, owner, repo)]


# ── Repo-scoped reads (issue↔PR linking UI) ─────────────────────────────────
# The issue page operates under /repos/{owner}/{repo} and doesn't know the workspace
# slug, so these resolve the repo's workspace → installation token internally. Auth is
# repo-membership (ensure_repo_access), matching the other repo-scoped routers.

def _repo_or_404(owner: str, repo: str, db: Session, current_user: User) -> Repository:
    repository = (db.query(Repository)
                  .join(User, Repository.owner_id == User.id)
                  .filter(User.username == owner, Repository.name == repo)
                  .first())
    if not repository:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")
    ensure_repo_access(repository, current_user, db)
    return repository


def _repo_token(repository: Repository, db: Session):
    """The installation token for this repo's workspace, or None when not connected."""
    if not repository.workspace_id:
        return None
    if github_install.get_install(db, repository.workspace_id) is None:
        return None
    return github_install.installation_token(db, repository.workspace_id)


@github_repo_router.get("/status", response_model=GitHubRepoLinkStatus)
async def github_repo_status(owner: str, repo: str, db: Session = Depends(get_db),
                             current_user: User = Depends(get_current_user)):
    """Whether this repo's workspace has the GitHub App installed, plus the linked
    GitHub owner/repo — drives the PR/branch picker on the issue page."""
    repository = _repo_or_404(owner, repo, db, current_user)
    connected = bool(repository.workspace_id
                     and github_install.get_install(db, repository.workspace_id) is not None)
    return GitHubRepoLinkStatus(
        connected=connected,
        github_owner=repository.github_owner,
        github_repo=repository.github_repo,
        github_default_branch=repository.github_default_branch,
        linked=bool(repository.github_owner and repository.github_repo),
    )


@github_repo_router.get("/pulls", response_model=list[GitHubPR])
async def github_repo_pulls(owner: str, repo: str, state: str = "open",
                            db: Session = Depends(get_db),
                            current_user: User = Depends(get_current_user)):
    """PRs for the GitHub repo this repository is linked to (server-side, tokenless)."""
    repository = _repo_or_404(owner, repo, db, current_user)
    if not (repository.github_owner and repository.github_repo):
        return []
    token = _repo_token(repository, db)
    if not token:
        return []
    out: list[GitHubPR] = []
    for p in github_api.list_pull_requests(token, repository.github_owner,
                                           repository.github_repo, state=state):
        out.append(GitHubPR(
            number=p.get("number"), title=p.get("title") or "", state=p.get("state") or "open",
            html_url=p.get("html_url"), author=(p.get("user") or {}).get("login"),
            branch=(p.get("head") or {}).get("ref"), base=(p.get("base") or {}).get("ref"),
            draft=bool(p.get("draft")), merged_at=p.get("merged_at"), created_at=p.get("created_at"),
        ))
    return out


@github_repo_router.get("/branches", response_model=list[GitHubBranch])
async def github_repo_branches(owner: str, repo: str, db: Session = Depends(get_db),
                               current_user: User = Depends(get_current_user)):
    """Branches for the linked GitHub repo (server-side, tokenless)."""
    repository = _repo_or_404(owner, repo, db, current_user)
    if not (repository.github_owner and repository.github_repo):
        return []
    token = _repo_token(repository, db)
    if not token:
        return []
    return [GitHubBranch(name=b.get("name"), sha=(b.get("commit") or {}).get("sha"),
                         protected=bool(b.get("protected")))
            for b in github_api.list_branches(token, repository.github_owner, repository.github_repo)]


@github_setup_router.get("/setup/callback", name="github_setup_callback")
async def github_setup_callback(request: Request, installation_id: int = None,
                                setup_action: str = None, state: str = None,
                                db: Session = Depends(get_db)):
    """GitHub redirects here after the owner installs the App. We bind the installation
    to the workspace (carried in ``state``), read its account info, and bounce back to
    the frontend Settings page."""
    front = settings.FRONTEND_BASE_URL.rstrip("/")
    if not installation_id or not state:
        return RedirectResponse(f"{front}/settings?github_error=missing_params")
    workspace_id = github_install.verify_state(state)
    if not workspace_id:
        return RedirectResponse(f"{front}/settings?github_error=bad_state")
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if ws is None:
        return RedirectResponse(f"{front}/settings?github_error=workspace_missing")

    creds = github_install.workspace_credentials(db, ws.id)
    if not (creds["app_id"] and creds["private_key"]):
        return RedirectResponse(f"{front}/settings?github_error=not_configured")

    info = github_api.get_installation(installation_id, app_id=creds["app_id"],
                                       private_key=creds["private_key"]) or {}
    account = info.get("account") or {}

    install = github_install.get_install(db, ws.id)
    if install is None:
        install = WorkspaceGitHubInstall(workspace_id=ws.id)
        db.add(install)
    github_install.invalidate_token(installation_id)
    install.installation_id = installation_id
    install.account_login = account.get("login")
    install.account_type = account.get("type")
    install.account_id = account.get("id")
    install.target_type = info.get("target_type")
    install.repository_selection = info.get("repository_selection")
    install.raw = {k: v for k, v in info.items() if k != "account"} or None
    db.commit()
    return RedirectResponse(f"{front}/settings?github_connected={ws.slug}")


@github_webhook_router.post("/webhooks")
async def github_webhook(request: Request, db: Session = Depends(get_db)):
    """Single GitHub App webhook endpoint. Verifies the HMAC signature against the
    installation's webhook secret, then syncs ``pull_request`` events onto any linked
    PRs we already track (state/title/branch/merge). We never auto-create issue links —
    only refresh PRs that were explicitly linked to an issue."""
    body = await request.body()
    event = request.headers.get("X-GitHub-Event", "")
    sig = request.headers.get("X-Hub-Signature-256")

    import json
    try:
        payload = json.loads(body)
    except (ValueError, TypeError):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid JSON")

    installation_id = (payload.get("installation") or {}).get("id")
    secret = github_install.webhook_secret_for_installation(db, installation_id) if installation_id else \
        settings.GITHUB_APP_WEBHOOK_SECRET
    if not github_api.verify_webhook_signature(secret or "", body, sig):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Bad signature")

    if event == "ping":
        return {"ok": True}
    if event != "pull_request":
        return {"ok": True, "ignored": event}

    pr = payload.get("pull_request") or {}
    repo_obj = payload.get("repository") or {}
    owner = (repo_obj.get("owner") or {}).get("login")
    repo_name = repo_obj.get("name")
    pr_number = pr.get("number")
    if not (owner and repo_name and pr_number):
        return {"ok": True, "ignored": "incomplete"}

    repository = (db.query(Repository)
                  .filter(Repository.github_owner == owner, Repository.github_repo == repo_name)
                  .first())
    if repository is None:
        return {"ok": True, "matched": 0}

    rows = (db.query(LinkedPullRequest)
            .filter(LinkedPullRequest.repository_id == repository.id,
                    LinkedPullRequest.github_pr_number == pr_number)
            .all())
    new_state = "merged" if pr.get("merged") else pr.get("state", "open")
    for row in rows:
        row.state = new_state
        row.title = pr.get("title") or row.title
        row.branch = (pr.get("head") or {}).get("ref") or row.branch
        row.author = (pr.get("user") or {}).get("login") or row.author
        if pr.get("merged_at") and row.merged_at is None:
            from datetime import datetime
            try:
                row.merged_at = datetime.fromisoformat(pr["merged_at"].replace("Z", "+00:00"))
            except (ValueError, TypeError):
                pass
    if rows:
        db.commit()
    return {"ok": True, "matched": len(rows)}
