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
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..core.config import settings
from ..core.crypto import encrypt_secret
from ..core.database import get_db
from ..core.access import ensure_repo_access
from ..middleware.auth import get_current_user
from ..models.user import User
from ..models.workspace import Workspace
from ..models.repository import Repository
from ..models.issue import Issue
from ..models.linked_pr import LinkedPullRequest
from ..models.repository_github_link import RepositoryGitHubLink
from ..models.github_integration import (
    WorkspaceGitHubConfig, WorkspaceGitHubInstall, WorkspaceGitHubOAuth,
)
from ..schemas.github import (
    GitHubInstallStatus, GitHubCredentialsUpdate, GitHubCredentialsStatus,
    GitHubRepo, GitHubPR, GitHubBranch, GitHubRepoLinkStatus,
)
from ..services import github_install, issue_ref_linker
from ..services.connectors import github_api
from ..services.ci_ingest import ingest_ci_run, CIIngestError
from ..schemas.ci import CIRunIngest, CIStageResult

logger = logging.getLogger(__name__)

github_ws_router = APIRouter()
github_repo_router = APIRouter()
github_oauth_router = APIRouter()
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


def _require_token(slug: str, db: Session, current_user: User) -> tuple[Workspace, str, str]:
    """Owner-authed + an active token as ``(ws, token, kind)`` — App install token or
    OAuth user token. 400 with a clear reason when neither is connected."""
    ws = _ws_owner_or_403(slug, db, current_user)
    pair = github_install.workspace_token(db, ws.id)
    if pair is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="GitHub is not connected for this workspace (install the App or connect via OAuth)")
    token, kind = pair
    return ws, token, kind


def _oauth_redirect_uri(request: Request) -> str:
    return settings.GITHUB_OAUTH_REDIRECT_URI or str(request.url_for("github_oauth_callback"))


@github_ws_router.get("", response_model=GitHubInstallStatus)
async def github_status(slug: str, request: Request, db: Session = Depends(get_db),
                        current_user: User = Depends(get_current_user)):
    """Connection state (owner only) — App install URL + OAuth authorize URL."""
    ws = _ws_owner_or_403(slug, db, current_user)
    install = github_install.get_install(db, ws.id)
    creds = github_install.workspace_credentials(db, ws.id)
    configured = bool(creds["app_id"] and creds["private_key"] and creds["app_slug"])
    install_url = None
    if configured:
        install_url = github_api.install_url(app_slug=creds["app_slug"], state=github_install.sign_state(ws.id))

    oauth = github_install.get_oauth(db, ws.id)
    oauth_configured = github_install.oauth_configured()
    oauth_authorize_url = None
    if oauth_configured:
        oc = github_install.oauth_credentials()
        oauth_authorize_url = github_api.oauth_authorize_url(
            client_id=oc["client_id"], redirect_uri=_oauth_redirect_uri(request),
            state=github_install.sign_state(ws.id), scopes=oc["scopes"])

    return GitHubInstallStatus(
        configured=configured,
        connected=install is not None,
        account_login=install.account_login if install else None,
        account_type=install.account_type if install else None,
        repository_selection=install.repository_selection if install else None,
        install_url=install_url,
        oauth_configured=oauth_configured,
        oauth_connected=oauth is not None,
        oauth_login=oauth.github_login if oauth else None,
        oauth_authorize_url=oauth_authorize_url,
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


@github_ws_router.delete("/oauth", status_code=status.HTTP_204_NO_CONTENT)
async def github_oauth_disconnect(slug: str, db: Session = Depends(get_db),
                                  current_user: User = Depends(get_current_user)):
    """Drop the workspace's OAuth ("Connect with GitHub") token."""
    ws = _ws_owner_or_403(slug, db, current_user)
    oauth = github_install.get_oauth(db, ws.id)
    if oauth:
        db.delete(oauth)
        db.commit()


@github_ws_router.get("/repos", response_model=list[GitHubRepo])
async def github_repos(slug: str, db: Session = Depends(get_db),
                       current_user: User = Depends(get_current_user)):
    """All repositories we can see — the picker for issue↔repo linking. Uses the App
    installation's repos when installed, else the OAuth user's repos."""
    ws, token, kind = _require_token(slug, db, current_user)
    raw = (github_api.list_installation_repositories(token) if kind == "app"
           else github_api.list_user_repositories(token))
    out: list[GitHubRepo] = []
    for r in raw:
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
    ws, token, _kind = _require_token(slug, db, current_user)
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
    ws, token, _kind = _require_token(slug, db, current_user)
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
    """The GitHub token for this repo's workspace (App install or OAuth), or None."""
    if not repository.workspace_id:
        return None
    pair = github_install.workspace_token(db, repository.workspace_id)
    return pair[0] if pair else None


@github_repo_router.get("/status", response_model=GitHubRepoLinkStatus)
async def github_repo_status(owner: str, repo: str, db: Session = Depends(get_db),
                             current_user: User = Depends(get_current_user)):
    """Whether this repo's workspace is connected to GitHub (App install or OAuth), plus
    the linked GitHub owner/repo — drives the PR/branch picker on the issue page."""
    repository = _repo_or_404(owner, repo, db, current_user)
    connected = bool(repository.workspace_id
                     and github_install.workspace_connected(db, repository.workspace_id))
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


@github_repo_router.post("/reconcile-prs")
async def reconcile_repo_prs(owner: str, repo: str, db: Session = Depends(get_db),
                             current_user: User = Depends(get_current_user)):
    """Pull current PR state from GitHub and update this repo's tracked PRs — a backstop
    for missed ``pull_request`` webhook deliveries (so `merged` state, and thus the
    requirements-coverage `enforced` bucket, doesn't silently drift). On-demand: the
    coverage board calls this before recomputing. Only non-merged links are refreshed;
    the recent-updated batch (100) covers just-merged PRs, which is what reconciliation needs."""
    repository = _repo_or_404(owner, repo, db, current_user)
    if not (repository.github_owner and repository.github_repo):
        return {"checked": 0, "updated": 0, "reason": "repo not linked to a GitHub repo"}
    token = _repo_token(repository, db)
    if not token:
        return {"checked": 0, "updated": 0, "reason": "workspace not connected to GitHub"}

    gh = {p.get("number"): p for p in github_api.list_pull_requests(
        token, repository.github_owner, repository.github_repo, state="all", limit=100)}
    rows = (db.query(LinkedPullRequest)
            .filter(LinkedPullRequest.repository_id == repository.id,
                    LinkedPullRequest.state != "merged")
            .all())
    updated = merged = 0
    for row in rows:
        p = gh.get(row.github_pr_number)
        if not p:
            continue
        merged_at = _parse_gh_ts(p.get("merged_at"))
        new_state = "merged" if merged_at else (p.get("state") or row.state)
        changed = False
        if new_state != row.state:
            row.state = new_state
            changed = True
        if merged_at and row.merged_at is None:
            row.merged_at = merged_at
            changed = True
        title = p.get("title")
        if title and title != row.title:
            row.title = title
            changed = True
        if changed:
            updated += 1
            if new_state == "merged":
                merged += 1
    if updated:
        db.commit()
    return {"checked": len(rows), "on_github": len(gh), "updated": updated, "merged": merged}


# ── additional GitHub repo links (Phase 3: a project may relate to many repos) ──

def _repo_owner_or_403(owner: str, repo: str, db: Session, current_user: User) -> Repository:
    repository = _repo_or_404(owner, repo, db, current_user)
    if repository.owner_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Repository owner only")
    return repository


class RepoLinkIn(BaseModel):
    github_owner: str
    github_repo: str


def _link_out(row: RepositoryGitHubLink) -> dict:
    return {"id": str(row.id), "github_owner": row.github_owner, "github_repo": row.github_repo}


@github_repo_router.get("/links")
async def list_repo_github_links(owner: str, repo: str, db: Session = Depends(get_db),
                                 current_user: User = Depends(get_current_user)):
    """Additional GitHub repos this project relates to (beyond the legacy 1:1 binding)."""
    repository = _repo_or_404(owner, repo, db, current_user)
    rows = (db.query(RepositoryGitHubLink)
            .filter(RepositoryGitHubLink.repository_id == repository.id).all())
    return [_link_out(r) for r in rows]


@github_repo_router.post("/links", status_code=status.HTTP_201_CREATED)
async def add_repo_github_link(owner: str, repo: str, data: RepoLinkIn,
                               db: Session = Depends(get_db),
                               current_user: User = Depends(get_current_user)):
    """Associate another GitHub repo with this project (owner only). Idempotent."""
    repository = _repo_owner_or_403(owner, repo, db, current_user)
    go, gr = data.github_owner.strip(), data.github_repo.strip()
    if not (go and gr):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="github_owner and github_repo are required")
    row = (db.query(RepositoryGitHubLink)
           .filter_by(repository_id=repository.id, github_owner=go, github_repo=gr).first())
    if row is None:
        row = RepositoryGitHubLink(repository_id=repository.id, github_owner=go, github_repo=gr)
        db.add(row)
        db.commit()
        db.refresh(row)
    return _link_out(row)


@github_repo_router.delete("/links/{link_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_repo_github_link(owner: str, repo: str, link_id: str,
                                  db: Session = Depends(get_db),
                                  current_user: User = Depends(get_current_user)):
    """Remove an additional GitHub repo association (owner only)."""
    repository = _repo_owner_or_403(owner, repo, db, current_user)
    row = (db.query(RepositoryGitHubLink)
           .filter_by(id=link_id, repository_id=repository.id).first())
    if row is not None:
        db.delete(row)
        db.commit()
    return


@github_setup_router.get("/setup/callback", name="github_setup_callback")
async def github_setup_callback(request: Request, installation_id: int = None,
                                setup_action: str = None, state: str = None,
                                db: Session = Depends(get_db)):
    """GitHub redirects here after the owner installs the App. We bind the installation
    to the workspace (carried in ``state``), read its account info, and bounce back to
    the frontend Settings page."""
    front = settings.FRONTEND_BASE_URL.rstrip("/")
    if not installation_id:
        return RedirectResponse(f"{front}/settings?github_error=missing_params")

    # Preferred path: the in-app Install button carries a signed state binding the workspace.
    workspace_id = github_install.verify_state(state) if state else None
    if workspace_id:
        ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
        if ws is None:
            return RedirectResponse(f"{front}/settings?github_error=workspace_missing")
        creds = github_install.workspace_credentials(db, ws.id)
        if not (creds["app_id"] and creds["private_key"]):
            return RedirectResponse(f"{front}/settings?github_error=not_configured")
        info = github_api.get_installation(installation_id, app_id=creds["app_id"],
                                           private_key=creds["private_key"]) or {}
        github_install.bind_install(db, ws.id, installation_id, info)
        db.commit()
        return RedirectResponse(f"{front}/settings?github_connected={ws.slug}")

    # Stateless fallback: installed/reconfigured directly on GitHub (no signed state).
    # Resolve the owning workspace by which configured App authenticates for this install.
    bound_ws_id = github_install.bind_installation_stateless(db, installation_id)
    if bound_ws_id is not None:
        db.commit()
        ws = db.query(Workspace).filter(Workspace.id == bound_ws_id).first()
        return RedirectResponse(f"{front}/settings?github_connected={ws.slug if ws else ''}")
    return RedirectResponse(f"{front}/settings?github_error=bad_state")


@github_oauth_router.get("/oauth/callback", name="github_oauth_callback")
async def github_oauth_callback(request: Request, code: str = None, state: str = None,
                                error: str = None, installation_id: int = None,
                                db: Session = Depends(get_db)):
    """GitHub redirects here after the owner authorizes the OAuth App ("Connect with
    GitHub"). Exchanges the code for a user token, stores it per workspace (encrypted),
    then bounces back to Settings.

    When the App has "Request user authorization (OAuth) during installation" enabled,
    GitHub disables the Setup URL and sends the post-install redirect HERE instead, with
    an ``installation_id`` alongside ``code``. In that case we ALSO bind the App install,
    so a single flow connects both the OAuth token and the installation."""
    front = settings.FRONTEND_BASE_URL.rstrip("/")
    if error or not code or not state:
        return RedirectResponse(f"{front}/settings?github_error={error or 'missing_code'}")
    workspace_id = github_install.verify_state(state)
    if not workspace_id:
        return RedirectResponse(f"{front}/settings?github_error=bad_state")
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if ws is None:
        return RedirectResponse(f"{front}/settings?github_error=workspace_missing")

    oc = github_install.oauth_credentials()
    if not (oc["client_id"] and oc["client_secret"]):
        return RedirectResponse(f"{front}/settings?github_error=oauth_not_configured")
    data = github_api.exchange_oauth_code(
        code, client_id=oc["client_id"], client_secret=oc["client_secret"],
        redirect_uri=_oauth_redirect_uri(request))
    if data is None:
        return RedirectResponse(f"{front}/settings?github_error=exchange_failed")

    token = data["access_token"]
    user = github_api.get_authenticated_user(token) or {}
    oauth = github_install.get_oauth(db, ws.id)
    if oauth is None:
        oauth = WorkspaceGitHubOAuth(workspace_id=ws.id)
        db.add(oauth)
    oauth.access_token_enc = encrypt_secret(token)
    oauth.github_login = user.get("login")
    oauth.github_user_id = user.get("id")
    oauth.scope = data.get("scope")

    # OAuth-during-install: also bind the App installation carried on this redirect, so
    # the workspace ends up fully connected (webhooks/commit-linking need the install).
    if installation_id:
        creds = github_install.workspace_credentials(db, ws.id)
        if creds["app_id"] and creds["private_key"]:
            try:
                info = github_api.get_installation(installation_id, app_id=creds["app_id"],
                                                   private_key=creds["private_key"]) or {}
                github_install.bind_install(db, ws.id, installation_id, info,
                                            installed_by_id=None)
            except Exception:
                logger.exception("oauth callback: install bind failed for ws %s", ws.id)

    db.commit()
    return RedirectResponse(f"{front}/settings?github_connected={ws.slug}")


def _parse_gh_ts(value):
    """Parse a GitHub ISO-8601 timestamp ('...Z') to a datetime, or None."""
    if not value:
        return None
    from datetime import datetime
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None


def _handle_installation_event(db: Session, payload: dict) -> dict:
    """The ``installation`` webhook — bind/unbind the install WITHOUT the OAuth state, so
    installing (or reconfiguring) directly on GitHub connects the workspace too. Routes to
    the workspace by ``installation.app_id`` (verified upstream via the matching secret)."""
    inst = payload.get("installation") or {}
    installation_id = inst.get("id")
    action = payload.get("action")
    if not installation_id:
        return {"ok": True, "event": "installation", "ignored": "no installation id"}

    if action == "deleted":
        removed = github_install.unbind_install(db, installation_id)
        if removed:
            db.commit()
        return {"ok": True, "event": "installation", "action": action, "unbound": removed}

    # created / new_permissions_accepted / suspend / unsuspend → (re)bind.
    ws_id = github_install.resolve_workspace_by_app_id(db, inst.get("app_id"))
    if ws_id is None:
        row = github_install.resolve_install_by_installation_id(db, installation_id)
        ws_id = row.workspace_id if row else None
    if ws_id is None:
        return {"ok": True, "event": "installation", "ignored": "no workspace for app_id"}

    github_install.bind_install(db, ws_id, installation_id, inst)
    db.commit()
    return {"ok": True, "event": "installation", "action": action, "bound": True}


# workflow_run.conclusion → CIRun.status (one of CI_RUN_STATUSES). skipped/cancelled
# are recorded as 'error' so they neither pass nor fail a gate silently.
_WF_CONCLUSION_TO_STATUS = {
    "success": "passed", "neutral": "passed",
    "failure": "failed", "timed_out": "failed", "startup_failure": "failed",
    "action_required": "failed",
    "cancelled": "error", "stale": "error", "skipped": "error",
}

# Map a workflow's name to a CI stage by keyword (order matters — most specific first).
_WF_NAME_STAGES = (
    ("e2e", "E2E_TEST"), ("integration", "INTEGRATION_TEST"), ("unit", "UNIT_TEST"),
    ("test", "UNIT_TEST"), ("lint", "LINT"), ("security", "SECURITY_SCAN"),
    ("coverage", "COVERAGE"), ("build", "BUILD"),
)


def _workflow_stage(name: str | None) -> str:
    n = (name or "").lower()
    for kw, stage in _WF_NAME_STAGES:
        if kw in n:
            return stage
    return "BUILD"  # safe default; only gates if the repo lists BUILD as required


def _handle_workflow_run_event(db: Session, payload: dict, workspace_id) -> dict:
    """The ``workflow_run`` webhook — a *coarse*, per-workflow pass/fail signal.

    GitHub sends the workflow's conclusion (not per-test results), so this records a
    single stage-level ``CIRun`` and mirrors the linked PR's ci_status. It correlates
    to work via the run's associated PRs → the issues those PRs are linked to. It does
    NOT create per-test ``TestResult`` rows, so acceptance-criterion auto-flip and the
    per-clause coverage buckets still require the richer ``POST /api/v1/ci/runs`` push.
    """
    if payload.get("action") != "completed":
        return {"ok": True, "event": "workflow_run", "ignored": "action not completed"}
    wr = payload.get("workflow_run") or {}
    status_ = _WF_CONCLUSION_TO_STATUS.get((wr.get("conclusion") or "").lower())
    if status_ is None:
        return {"ok": True, "event": "workflow_run", "ignored": f"conclusion {wr.get('conclusion')!r}"}

    pr_numbers = [p.get("number") for p in (wr.get("pull_requests") or []) if p.get("number")]
    if not pr_numbers:
        return {"ok": True, "event": "workflow_run", "matched": 0,
                "reason": "no associated PRs to correlate to an issue"}

    rows = (db.query(LinkedPullRequest)
            .join(Repository, LinkedPullRequest.repository_id == Repository.id)
            .filter(Repository.workspace_id == workspace_id,
                    LinkedPullRequest.github_pr_number.in_(pr_numbers))
            .all())
    if not rows:
        return {"ok": True, "event": "workflow_run", "matched": 0,
                "reason": "no linked PRs for these numbers"}

    stage = _workflow_stage(wr.get("name"))
    run_id = str(wr["id"]) if wr.get("id") is not None else None
    slug = (payload.get("repository") or {}).get("full_name") or ""
    ci_runs = 0
    seen: set = set()
    for row in rows:
        if row.issue_id in seen:
            continue
        seen.add(row.issue_id)
        issue = db.query(Issue).filter(Issue.id == row.issue_id).first()
        if not issue:
            continue
        repository = db.query(Repository).filter(Repository.id == issue.repository_id).first()
        if not repository:
            continue
        try:
            ingest_ci_run(db, repository, CIRunIngest(
                scope="issue", repository=slug, issue_number=issue.number,
                commit_sha=wr.get("head_sha"), pr_number=row.github_pr_number,
                github_run_id=run_id, github_run_url=wr.get("html_url"),
                workflow=wr.get("name"), job=wr.get("name"),
                stages=[CIStageResult(name=stage, status=status_)],
            ))
            ci_runs += 1
        except CIIngestError:
            logger.exception("workflow_run ingest failed for issue #%s", issue.number)
    return {"ok": True, "event": "workflow_run", "matched": len(rows),
            "ci_runs": ci_runs, "stage": stage, "status": status_}


@github_webhook_router.post("/webhooks")
async def github_webhook(request: Request, db: Session = Depends(get_db)):
    """Single GitHub App webhook endpoint. Verifies the HMAC signature against the
    installation's webhook secret, then:

    * ``push``         → auto-links each commit to any issue its message references via
                         ``#N`` (link-only; never closes the issue — accountability for
                         releasing work sits with humans).
    * ``pull_request`` → refreshes state/title/branch/merge of PRs already linked to an
                         issue, AND auto-links the PR to any issue its title/body
                         references via ``#N``.

    Auto-linking is idempotent and scoped to issue numbers that exist in the repo, so
    replays and unrelated ``#N`` noise don't create junk links."""
    body = await request.body()
    event = request.headers.get("X-GitHub-Event", "")
    sig = request.headers.get("X-Hub-Signature-256")

    import json
    try:
        payload = json.loads(body)
    except (ValueError, TypeError):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid JSON")

    secret = github_install.webhook_secret_for_event(db, payload)
    if not github_api.verify_webhook_signature(secret or "", body, sig):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Bad signature")

    if event == "ping":
        return {"ok": True}
    if event == "installation":
        return _handle_installation_event(db, payload)
    if event not in ("push", "pull_request", "workflow_run"):
        return {"ok": True, "ignored": event}

    # Repo-agnostic linking (docs/issue-linking-plan.md): resolve the WORKSPACE from the
    # installation (not from a bound project), then resolve references from the text —
    # qualified owner/project#N + bd:<id> link to any issue in the workspace; bare #N
    # falls back to the uniquely-bound source repo. The source GitHub repo need not be a
    # registered project.
    repo_obj = payload.get("repository") or {}
    source_owner = (repo_obj.get("owner") or {}).get("login")
    source_repo = repo_obj.get("name")

    installation_id = (payload.get("installation") or {}).get("id")
    install = (github_install.resolve_install_by_installation_id(db, installation_id)
               if installation_id else None)
    workspace_id = install.workspace_id if install else None
    if workspace_id is None:
        return {"ok": True, "matched": 0, "reason": "installation not bound to a workspace"}

    if event == "workflow_run":
        return _handle_workflow_run_event(db, payload, workspace_id)

    if event == "push":
        branch = (payload.get("ref") or "").split("/")[-1] or None
        linked = 0
        for c in (payload.get("commits") or []):
            sha = c.get("id") or c.get("sha")
            if not sha:
                continue
            issues = issue_ref_linker.resolve_from_text(
                db, c.get("message"), workspace_id=workspace_id,
                source_owner=source_owner, source_repo=source_repo)
            linked += issue_ref_linker.link_commit_to_issues(
                db, issues,
                commit_sha=sha,
                message=c.get("message"),
                author=((c.get("author") or {}).get("username")
                        or (c.get("author") or {}).get("name")),
                commit_url=c.get("url"),
                branch=branch,
                committed_at=_parse_gh_ts(c.get("timestamp")),
            )
        if linked:
            db.commit()
        return {"ok": True, "event": "push", "linked": linked}

    # event == "pull_request"
    pr = payload.get("pull_request") or {}
    pr_number = pr.get("number")
    if not pr_number:
        return {"ok": True, "ignored": "incomplete"}

    new_state = "merged" if pr.get("merged") else pr.get("state", "open")
    merged_at = _parse_gh_ts(pr.get("merged_at"))

    # 1) Refresh PRs already linked to an issue anywhere in this workspace.
    rows = (db.query(LinkedPullRequest)
            .join(Repository, LinkedPullRequest.repository_id == Repository.id)
            .filter(Repository.workspace_id == workspace_id,
                    LinkedPullRequest.github_pr_number == pr_number)
            .all())
    for row in rows:
        row.state = new_state
        row.title = pr.get("title") or row.title
        row.branch = (pr.get("head") or {}).get("ref") or row.branch
        row.author = (pr.get("user") or {}).get("login") or row.author
        if merged_at and row.merged_at is None:
            row.merged_at = merged_at

    # 2) Auto-link the PR to any issue its title/body references (idempotent).
    issues = issue_ref_linker.resolve_from_text(
        db, pr.get("title"), pr.get("body"), workspace_id=workspace_id,
        source_owner=source_owner, source_repo=source_repo)
    linked = issue_ref_linker.link_pr_to_issues(
        db, issues,
        github_pr_number=pr_number,
        github_pr_url=pr.get("html_url") or pr.get("url") or "",
        title=pr.get("title") or f"PR #{pr_number}",
        state=new_state,
        author=(pr.get("user") or {}).get("login"),
        branch=(pr.get("head") or {}).get("ref"),
        merged_at=merged_at,
    )
    if rows or linked:
        db.commit()
    return {"ok": True, "event": "pull_request", "matched": len(rows), "linked": linked}
