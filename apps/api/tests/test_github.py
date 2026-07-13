"""GitHub App integration: per-workspace credentials, install flow, server-side reads,
and the HMAC-verified pull_request webhook sync.

The GitHub network surface (token minting, repo/PR listing, installation lookup) is
monkeypatched — these tests cover OUR routing/auth/state/signature logic, not GitHub's.
"""

import hashlib
import hmac
import json
import uuid

import pytest

from app.core.config import settings
from app.models.workspace import Workspace
from app.models.linked_pr import LinkedPullRequest
from app.models.linked_commit import LinkedCommit
from app.models.github_integration import (
    WorkspaceGitHubConfig, WorkspaceGitHubInstall, WorkspaceGitHubOAuth,
)
from app.services import github_install
from app.services.connectors import github_api
from app.core.crypto import encrypt_secret as _enc


def _uniq(p):
    return f"{p}{uuid.uuid4().hex[:8]}"


@pytest.fixture(autouse=True)
def _clear_token_cache():
    """The installation-token cache is module-level; reset it so reused installation
    ids (777 across tests) don't leak a token minted by another test's monkeypatch."""
    github_install._token_cache.clear()
    yield
    github_install._token_cache.clear()


@pytest.fixture()
def workspace(db, owner):
    ws = Workspace(name=_uniq("WS "), slug=_uniq("ws-"), owner_id=owner.id)
    db.add(ws)
    db.flush()
    return ws


@pytest.fixture()
def platform_app(monkeypatch):
    """Resolve platform-env App credentials so `configured` is True without a DB config."""
    monkeypatch.setattr(settings, "GITHUB_APP_ID", "12345", raising=False)
    monkeypatch.setattr(settings, "GITHUB_APP_SLUG", "my-app", raising=False)
    monkeypatch.setattr(settings, "GITHUB_APP_PRIVATE_KEY", "-----FAKE KEY-----", raising=False)
    monkeypatch.setattr(settings, "GITHUB_APP_WEBHOOK_SECRET", "whsec", raising=False)


@pytest.fixture()
def platform_oauth(monkeypatch):
    """Resolve platform-env OAuth App credentials (the "Connect with GitHub" path)."""
    monkeypatch.setattr(settings, "GITHUB_OAUTH_CLIENT_ID", "Iv1.oauth", raising=False)
    monkeypatch.setattr(settings, "GITHUB_OAUTH_CLIENT_SECRET", "oauthsecret", raising=False)


# ── credentials ──────────────────────────────────────────────────────────────

def test_credentials_roundtrip_masks_secrets(client, db, workspace):
    """PUT stores per-workspace creds; GET reports presence but never returns secrets."""
    resp = client.put(f"/api/v1/workspaces/{workspace.slug}/github/credentials", json={
        "app_id": "999", "app_slug": "acme-app", "client_id": "Iv1.abc",
        "client_secret": "shh", "private_key": "-----PEM-----", "webhook_secret": "wh",
    })
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["app_id"] == "999"
    assert body["has_private_key"] is True
    assert body["has_client_secret"] is True
    assert body["using_workspace_config"] is True
    assert "private_key" not in body and "client_secret" not in body

    # Encrypted at rest, not plaintext.
    cfg = db.query(WorkspaceGitHubConfig).filter_by(workspace_id=workspace.id).first()
    assert cfg.private_key_enc and cfg.private_key_enc != "-----PEM-----"


def test_credentials_requires_owner(client, db, make_user, workspace):
    """A non-owner can't read or write a workspace's GitHub credentials."""
    client.set_user(make_user())
    assert client.get(f"/api/v1/workspaces/{workspace.slug}/github/credentials").status_code == 403
    assert client.put(f"/api/v1/workspaces/{workspace.slug}/github/credentials",
                       json={"app_id": "x"}).status_code == 403


# ── status / install url ───────────────────────────────────────────────────

def test_status_offers_install_url_when_configured(client, workspace, platform_app):
    resp = client.get(f"/api/v1/workspaces/{workspace.slug}/github")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["configured"] is True
    assert body["connected"] is False
    assert "github.com/apps/my-app/installations/new" in body["install_url"]
    assert "state=" in body["install_url"]


def test_status_not_configured_without_creds(client, workspace, monkeypatch):
    monkeypatch.setattr(settings, "GITHUB_APP_ID", None, raising=False)
    monkeypatch.setattr(settings, "GITHUB_APP_PRIVATE_KEY", None, raising=False)
    monkeypatch.setattr(settings, "GITHUB_APP_SLUG", None, raising=False)
    body = client.get(f"/api/v1/workspaces/{workspace.slug}/github").json()
    assert body["configured"] is False
    assert body["install_url"] is None


# ── repo listing (server-side) ─────────────────────────────────────────────

def test_repos_listing_maps_github_payload(client, db, workspace, platform_app, monkeypatch):
    db.add(WorkspaceGitHubInstall(workspace_id=workspace.id, installation_id=777,
                                  account_login="acme"))
    db.flush()
    monkeypatch.setattr(github_api, "create_installation_token",
                        lambda *a, **k: {"token": "ghs_x", "expires_at": "2099-01-01T00:00:00Z"})
    monkeypatch.setattr(github_api, "list_installation_repositories", lambda *a, **k: [
        {"id": 1, "full_name": "acme/web", "name": "web", "owner": {"login": "acme"},
         "private": True, "html_url": "https://github.com/acme/web", "default_branch": "main"},
    ])
    resp = client.get(f"/api/v1/workspaces/{workspace.slug}/github/repos")
    assert resp.status_code == 200, resp.text
    repos = resp.json()
    assert repos[0]["full_name"] == "acme/web"
    assert repos[0]["owner"] == "acme"
    assert repos[0]["private"] is True


def test_repos_requires_install(client, workspace, platform_app):
    """No install on file → 400, not a crash or empty 200."""
    assert client.get(f"/api/v1/workspaces/{workspace.slug}/github/repos").status_code == 400


# ── install callback ────────────────────────────────────────────────────────

def test_setup_callback_binds_install(client, db, workspace, platform_app, monkeypatch):
    monkeypatch.setattr(github_api, "get_installation", lambda *a, **k: {
        "account": {"login": "acme", "type": "Organization", "id": 42},
        "repository_selection": "selected", "target_type": "Organization",
    })
    state = github_install.sign_state(str(workspace.id))
    resp = client.get(f"/api/v1/github/setup/callback?installation_id=777&state={state}",
                      follow_redirects=False)
    assert resp.status_code in (302, 307)
    assert f"github_connected={workspace.slug}" in resp.headers["location"]

    install = db.query(WorkspaceGitHubInstall).filter_by(workspace_id=workspace.id).first()
    assert install is not None
    assert install.installation_id == 777
    assert install.account_login == "acme"
    assert install.repository_selection == "selected"


def test_setup_callback_bad_state_redirects_error(client, workspace, platform_app):
    resp = client.get("/api/v1/github/setup/callback?installation_id=1&state=forged",
                      follow_redirects=False)
    assert resp.status_code in (302, 307)
    assert "github_error=bad_state" in resp.headers["location"]


# ── webhook ──────────────────────────────────────────────────────────────────

def _sign(secret, body):
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def test_webhook_bad_signature_rejected(client, platform_app):
    body = json.dumps({"installation": {"id": 1}}).encode()
    resp = client.post("/api/v1/github/webhooks", content=body,
                       headers={"X-GitHub-Event": "pull_request",
                                "X-Hub-Signature-256": "sha256=deadbeef"})
    assert resp.status_code == 401


def test_webhook_pull_request_syncs_linked_pr(client, db, owner, repo, make_issue,
                                              workspace, platform_app):
    """A signed pull_request event refreshes the state of an already-linked PR."""
    repo.workspace_id = workspace.id
    repo.github_owner, repo.github_repo = "acme", "web"
    db.add(WorkspaceGitHubInstall(workspace_id=workspace.id, installation_id=777,
                                  account_login="acme"))
    issue = make_issue()
    pr = LinkedPullRequest(issue_id=issue.id, repository_id=repo.id, github_pr_number=5,
                           github_pr_url="https://github.com/acme/web/pull/5",
                           title="old", state="open")
    db.add(pr)
    db.flush()

    payload = {
        "installation": {"id": 777},
        "pull_request": {"number": 5, "title": "new title", "state": "closed",
                         "merged": True, "merged_at": "2099-01-01T00:00:00Z",
                         "head": {"ref": "feat/x"}, "user": {"login": "dev"}},
        "repository": {"name": "web", "owner": {"login": "acme"}},
    }
    body = json.dumps(payload).encode()
    resp = client.post("/api/v1/github/webhooks", content=body,
                       headers={"X-GitHub-Event": "pull_request",
                                "X-Hub-Signature-256": _sign("whsec", body)})
    assert resp.status_code == 200, resp.text
    assert resp.json()["matched"] == 1
    db.refresh(pr)
    assert pr.state == "merged"
    assert pr.title == "new title"
    assert pr.branch == "feat/x"


def test_webhook_ignores_non_pr_events(client, platform_app):
    body = json.dumps({"installation": {"id": 1}, "zen": "hi"}).encode()
    resp = client.post("/api/v1/github/webhooks", content=body,
                       headers={"X-GitHub-Event": "ping",
                                "X-Hub-Signature-256": _sign("whsec", body)})
    assert resp.status_code == 200
    assert resp.json()["ok"] is True


def _link_repo(db, repo, workspace):
    repo.workspace_id = workspace.id
    repo.github_owner, repo.github_repo = "acme", "web"
    db.add(WorkspaceGitHubInstall(workspace_id=workspace.id, installation_id=777))
    db.flush()


def test_webhook_push_autolinks_commit_by_ref(client, db, repo, make_issue, workspace, platform_app):
    """A push whose commit message says '#N' auto-links that commit to issue N."""
    _link_repo(db, repo, workspace)
    issue = make_issue()
    payload = {
        "installation": {"id": 777},
        "ref": "refs/heads/main",
        "repository": {"name": "web", "owner": {"login": "acme"}},
        "commits": [{"id": "abc1234def", "message": f"fix the bug (#{issue.number})",
                     "url": "https://github.com/acme/web/commit/abc1234def",
                     "author": {"username": "dev"}, "timestamp": "2099-01-01T00:00:00Z"}],
    }
    body = json.dumps(payload).encode()
    resp = client.post("/api/v1/github/webhooks", content=body,
                       headers={"X-GitHub-Event": "push", "X-Hub-Signature-256": _sign("whsec", body)})
    assert resp.status_code == 200, resp.text
    assert resp.json()["linked"] == 1
    lc = db.query(LinkedCommit).filter_by(issue_id=issue.id, commit_sha="abc1234def").first()
    assert lc is not None and lc.author == "dev"


def test_webhook_push_ignores_unknown_issue_ref(client, db, repo, workspace, platform_app):
    """A '#N' that doesn't resolve to a repo issue creates no link (no junk)."""
    _link_repo(db, repo, workspace)
    payload = {
        "installation": {"id": 777}, "ref": "refs/heads/main",
        "repository": {"name": "web", "owner": {"login": "acme"}},
        "commits": [{"id": "deadbeef", "message": "chore: bump deps (#999999)"}],
    }
    body = json.dumps(payload).encode()
    resp = client.post("/api/v1/github/webhooks", content=body,
                       headers={"X-GitHub-Event": "push", "X-Hub-Signature-256": _sign("whsec", body)})
    assert resp.json()["linked"] == 0
    assert db.query(LinkedCommit).filter_by(commit_sha="deadbeef").first() is None


def test_webhook_pull_request_autolinks_by_ref(client, db, repo, make_issue, workspace, platform_app):
    """A PR whose title references '#N' is auto-linked to issue N when not already linked."""
    _link_repo(db, repo, workspace)
    issue = make_issue()
    payload = {
        "installation": {"id": 777},
        "pull_request": {"number": 12, "title": f"Implements #{issue.number}", "state": "open",
                         "html_url": "https://github.com/acme/web/pull/12",
                         "head": {"ref": "feat/x"}, "user": {"login": "dev"}, "body": ""},
        "repository": {"name": "web", "owner": {"login": "acme"}},
    }
    body = json.dumps(payload).encode()
    resp = client.post("/api/v1/github/webhooks", content=body,
                       headers={"X-GitHub-Event": "pull_request", "X-Hub-Signature-256": _sign("whsec", body)})
    assert resp.status_code == 200, resp.text
    assert resp.json()["linked"] == 1
    pr = db.query(LinkedPullRequest).filter_by(issue_id=issue.id, github_pr_number=12).first()
    assert pr is not None and pr.title == f"Implements #{issue.number}"


# ── repo-scoped reads (issue PR/branch picker) ──────────────────────────────

def test_repo_status_reports_connection_and_link(client, db, repo, workspace, platform_app):
    repo.workspace_id = workspace.id
    repo.github_owner, repo.github_repo = "acme", "web"
    db.add(WorkspaceGitHubInstall(workspace_id=workspace.id, installation_id=777))
    db.flush()
    resp = client.get(f"/api/v1/repos/{repo.owner.username}/{repo.name}/github/status")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["connected"] is True
    assert body["linked"] is True
    assert body["github_owner"] == "acme"


def test_repo_pulls_proxy_to_github(client, db, repo, workspace, platform_app, monkeypatch):
    repo.workspace_id = workspace.id
    repo.github_owner, repo.github_repo = "acme", "web"
    db.add(WorkspaceGitHubInstall(workspace_id=workspace.id, installation_id=777))
    db.flush()
    monkeypatch.setattr(github_api, "create_installation_token",
                        lambda *a, **k: {"token": "ghs_x", "expires_at": "2099-01-01T00:00:00Z"})
    monkeypatch.setattr(github_api, "list_pull_requests", lambda *a, **k: [
        {"number": 9, "title": "feat", "state": "open", "html_url": "u",
         "user": {"login": "dev"}, "head": {"ref": "b"}, "base": {"ref": "main"}},
    ])
    resp = client.get(f"/api/v1/repos/{repo.owner.username}/{repo.name}/github/pulls")
    assert resp.status_code == 200, resp.text
    assert resp.json()[0]["number"] == 9
    assert resp.json()[0]["author"] == "dev"


def test_repo_pulls_empty_when_not_linked(client, db, repo, workspace, platform_app):
    """Repo with no github link → [] (not an error)."""
    repo.workspace_id = workspace.id
    db.add(WorkspaceGitHubInstall(workspace_id=workspace.id, installation_id=777))
    db.flush()
    resp = client.get(f"/api/v1/repos/{repo.owner.username}/{repo.name}/github/pulls")
    assert resp.status_code == 200
    assert resp.json() == []


# ── OAuth App ("Connect with GitHub") ────────────────────────────────────────

def test_status_offers_oauth_authorize_url(client, workspace, platform_oauth):
    body = client.get(f"/api/v1/workspaces/{workspace.slug}/github").json()
    assert body["oauth_configured"] is True
    assert body["oauth_connected"] is False
    assert "github.com/login/oauth/authorize" in body["oauth_authorize_url"]
    assert "state=" in body["oauth_authorize_url"]


def test_oauth_callback_stores_token(client, db, workspace, platform_oauth, monkeypatch):
    monkeypatch.setattr(github_api, "exchange_oauth_code",
                        lambda *a, **k: {"access_token": "gho_user", "scope": "repo"})
    monkeypatch.setattr(github_api, "get_authenticated_user",
                        lambda *a, **k: {"login": "devperson", "id": 99})
    state = github_install.sign_state(str(workspace.id))
    resp = client.get(f"/api/v1/github/oauth/callback?code=abc&state={state}", follow_redirects=False)
    assert resp.status_code in (302, 307)
    assert f"github_connected={workspace.slug}" in resp.headers["location"]

    row = db.query(WorkspaceGitHubOAuth).filter_by(workspace_id=workspace.id).first()
    assert row is not None
    assert row.github_login == "devperson"
    assert row.access_token_enc and row.access_token_enc != "gho_user"   # encrypted at rest


def test_oauth_callback_bad_state(client, workspace, platform_oauth):
    resp = client.get("/api/v1/github/oauth/callback?code=abc&state=forged", follow_redirects=False)
    assert resp.status_code in (302, 307)
    assert "github_error=bad_state" in resp.headers["location"]


def test_repos_listing_via_oauth(client, db, workspace, platform_oauth, monkeypatch):
    """No App install, but an OAuth token → repo listing uses /user/repos."""
    db.add(WorkspaceGitHubOAuth(workspace_id=workspace.id, github_login="dev",
                                access_token_enc=_enc("gho_user")))
    db.flush()
    called = {"user": False, "install": False}
    monkeypatch.setattr(github_api, "list_user_repositories",
                        lambda *a, **k: (called.__setitem__("user", True) or
                                         [{"id": 3, "full_name": "dev/proj", "name": "proj",
                                           "owner": {"login": "dev"}, "private": False}]))
    monkeypatch.setattr(github_api, "list_installation_repositories",
                        lambda *a, **k: (called.__setitem__("install", True) or []))
    resp = client.get(f"/api/v1/workspaces/{workspace.slug}/github/repos")
    assert resp.status_code == 200, resp.text
    assert resp.json()[0]["full_name"] == "dev/proj"
    assert called["user"] is True and called["install"] is False


def test_app_install_preferred_over_oauth(client, db, workspace, platform_app, platform_oauth, monkeypatch):
    """When both an App install and OAuth exist, the App installation token wins."""
    db.add(WorkspaceGitHubInstall(workspace_id=workspace.id, installation_id=777))
    db.add(WorkspaceGitHubOAuth(workspace_id=workspace.id, access_token_enc=_enc("gho_user")))
    db.flush()
    monkeypatch.setattr(github_api, "create_installation_token",
                        lambda *a, **k: {"token": "ghs_x", "expires_at": "2099-01-01T00:00:00Z"})
    used = {"install": False, "user": False}
    monkeypatch.setattr(github_api, "list_installation_repositories",
                        lambda *a, **k: (used.__setitem__("install", True) or []))
    monkeypatch.setattr(github_api, "list_user_repositories",
                        lambda *a, **k: (used.__setitem__("user", True) or []))
    client.get(f"/api/v1/workspaces/{workspace.slug}/github/repos")
    assert used["install"] is True and used["user"] is False


def test_oauth_disconnect(client, db, workspace, platform_oauth):
    db.add(WorkspaceGitHubOAuth(workspace_id=workspace.id, access_token_enc=_enc("gho_user")))
    db.flush()
    resp = client.delete(f"/api/v1/workspaces/{workspace.slug}/github/oauth")
    assert resp.status_code == 204
    assert db.query(WorkspaceGitHubOAuth).filter_by(workspace_id=workspace.id).first() is None


def test_repo_status_connected_via_oauth(client, db, repo, workspace, platform_oauth):
    """Repo-scoped status reports connected when only OAuth (no App) is present."""
    repo.workspace_id = workspace.id
    repo.github_owner, repo.github_repo = "dev", "proj"
    db.add(WorkspaceGitHubOAuth(workspace_id=workspace.id, access_token_enc=_enc("gho_user")))
    db.flush()
    body = client.get(f"/api/v1/repos/{repo.owner.username}/{repo.name}/github/status").json()
    assert body["connected"] is True
    assert body["linked"] is True


# ── robust install binding: installation webhook + stateless callback (bead 7gu) ──

def test_resolve_workspace_by_app_id(db, workspace):
    db.add(WorkspaceGitHubConfig(workspace_id=workspace.id, app_id="4242"))
    db.flush()
    assert github_install.resolve_workspace_by_app_id(db, 4242) == workspace.id
    assert github_install.resolve_workspace_by_app_id(db, "4242") == workspace.id
    assert github_install.resolve_workspace_by_app_id(db, 9999) is None
    assert github_install.resolve_workspace_by_app_id(db, None) is None


def test_installation_webhook_binds_by_app_id(client, db, workspace):
    """An `installation` event (created directly on GitHub) binds the workspace by app_id,
    verifying against that workspace's own webhook secret — no OAuth state needed."""
    db.add(WorkspaceGitHubConfig(workspace_id=workspace.id, app_id="999", app_slug="acme-app",
                                 webhook_secret_enc=_enc("wh"), private_key_enc=_enc("-----PEM-----")))
    db.flush()
    payload = {"action": "created",
               "installation": {"id": 888, "app_id": 999,
                                "account": {"login": "acme", "type": "Organization", "id": 42},
                                "target_type": "Organization", "repository_selection": "all"}}
    body = json.dumps(payload).encode()
    resp = client.post("/api/v1/github/webhooks", content=body,
                       headers={"X-GitHub-Event": "installation", "X-Hub-Signature-256": _sign("wh", body)})
    assert resp.status_code == 200, resp.text
    assert resp.json().get("bound") is True
    install = db.query(WorkspaceGitHubInstall).filter_by(workspace_id=workspace.id).first()
    assert install is not None
    assert install.installation_id == 888 and install.account_login == "acme"


def test_installation_webhook_deleted_unbinds(client, db, workspace):
    db.add(WorkspaceGitHubConfig(workspace_id=workspace.id, app_id="999", webhook_secret_enc=_enc("wh")))
    db.add(WorkspaceGitHubInstall(workspace_id=workspace.id, installation_id=888, account_login="acme"))
    db.flush()
    payload = {"action": "deleted", "installation": {"id": 888, "app_id": 999}}
    body = json.dumps(payload).encode()
    resp = client.post("/api/v1/github/webhooks", content=body,
                       headers={"X-GitHub-Event": "installation", "X-Hub-Signature-256": _sign("wh", body)})
    assert resp.status_code == 200, resp.text
    assert resp.json().get("unbound") is True
    assert db.query(WorkspaceGitHubInstall).filter_by(installation_id=888).first() is None


def test_installation_webhook_bad_signature_rejected(client, db, workspace):
    db.add(WorkspaceGitHubConfig(workspace_id=workspace.id, app_id="999", webhook_secret_enc=_enc("wh")))
    db.flush()
    payload = {"action": "created", "installation": {"id": 888, "app_id": 999, "account": {}}}
    body = json.dumps(payload).encode()
    resp = client.post("/api/v1/github/webhooks", content=body,
                       headers={"X-GitHub-Event": "installation", "X-Hub-Signature-256": _sign("wrong", body)})
    assert resp.status_code == 401


def test_repo_github_links_crud(client, db, repo, owner):
    """Phase 3: add / list / remove additional GitHub repos for a project (owner only)."""
    client.set_user(owner)
    base = f"/api/v1/repos/{repo.owner.username}/{repo.name}/github/links"
    # add
    r = client.post(base, json={"github_owner": "acme", "github_repo": "infra"})
    assert r.status_code == 201, r.text
    link_id = r.json()["id"]
    assert r.json()["github_owner"] == "acme" and r.json()["github_repo"] == "infra"
    # add is idempotent
    assert client.post(base, json={"github_owner": "acme", "github_repo": "infra"}).json()["id"] == link_id
    # list
    rows = client.get(base).json()
    assert any(x["id"] == link_id for x in rows)
    # delete
    assert client.delete(f"{base}/{link_id}").status_code == 204
    assert client.get(base).json() == []


def test_repo_github_links_owner_only(client, db, repo, owner, make_user):
    base = f"/api/v1/repos/{repo.owner.username}/{repo.name}/github/links"
    client.set_user(make_user())
    assert client.post(base, json={"github_owner": "a", "github_repo": "b"}).status_code == 403


def test_setup_callback_stateless_binds_without_state(client, db, workspace, monkeypatch):
    """Installed directly on GitHub (callback arrives with no state): resolve the owning
    workspace by which configured App authenticates for the installation, and bind."""
    db.add(WorkspaceGitHubConfig(workspace_id=workspace.id, app_id="999", app_slug="acme-app",
                                 private_key_enc=_enc("-----PEM-----"), webhook_secret_enc=_enc("wh")))
    db.flush()
    monkeypatch.setattr(github_api, "get_installation", lambda iid, app_id=None, private_key=None: {
        "app_id": 999, "account": {"login": "acme", "type": "Organization", "id": 42},
        "repository_selection": "all", "target_type": "Organization"})
    resp = client.get("/api/v1/github/setup/callback?installation_id=888", follow_redirects=False)
    assert resp.status_code in (302, 307)
    assert f"github_connected={workspace.slug}" in resp.headers["location"]
    assert db.query(WorkspaceGitHubInstall).filter_by(workspace_id=workspace.id).first() is not None


def test_oauth_callback_during_install_binds_install(client, db, workspace, platform_app,
                                                     platform_oauth, monkeypatch):
    """OAuth-during-install: the post-install redirect hits the OAuth callback with an
    installation_id → we store the OAuth token AND bind the App install in one flow."""
    db.add(WorkspaceGitHubConfig(workspace_id=workspace.id, app_id="12345", app_slug="my-app",
                                 private_key_enc=_enc("-----PEM-----")))
    db.flush()
    monkeypatch.setattr(github_api, "exchange_oauth_code",
                        lambda *a, **k: {"access_token": "gho_x", "scope": "repo"})
    monkeypatch.setattr(github_api, "get_authenticated_user", lambda *a, **k: {"login": "dev", "id": 7})
    monkeypatch.setattr(github_api, "get_installation", lambda *a, **k: {
        "account": {"login": "acme", "type": "Organization", "id": 42},
        "repository_selection": "all", "target_type": "Organization"})
    state = github_install.sign_state(str(workspace.id))
    resp = client.get(
        f"/api/v1/github/oauth/callback?code=abc&state={state}&installation_id=888",
        follow_redirects=False)
    assert resp.status_code in (302, 307)
    assert f"github_connected={workspace.slug}" in resp.headers["location"]
    # both connections recorded
    assert db.query(WorkspaceGitHubOAuth).filter_by(workspace_id=workspace.id).first() is not None
    install = db.query(WorkspaceGitHubInstall).filter_by(workspace_id=workspace.id).first()
    assert install is not None and install.installation_id == 888


# ── workflow_run webhook (coarse per-workflow CI signal, bead: github hooks) ──────

def _link_pr_to_issue(db, repo, issue, number=5, state="open"):
    pr = LinkedPullRequest(issue_id=issue.id, repository_id=repo.id, github_pr_number=number,
                           github_pr_url=f"https://github.com/acme/web/pull/{number}",
                           title="wip", state=state)
    db.add(pr)
    db.flush()
    return pr


def test_workflow_run_records_ci_run_for_linked_pr(client, db, repo, make_issue, workspace, platform_app):
    """A completed workflow_run correlated to a PR→issue records a stage-level CIRun
    and mirrors the PR's ci_status."""
    from app.models.ci import CIRun
    repo.workspace_id = workspace.id
    repo.github_owner, repo.github_repo = "acme", "web"
    db.add(WorkspaceGitHubInstall(workspace_id=workspace.id, installation_id=777))
    issue = make_issue()
    pr = _link_pr_to_issue(db, repo, issue, number=5)

    payload = {
        "action": "completed",
        "installation": {"id": 777},
        "repository": {"name": "web", "owner": {"login": "acme"}, "full_name": "acme/web"},
        "workflow_run": {"id": 42, "name": "Unit Tests", "conclusion": "success",
                         "head_sha": "abc123", "html_url": "https://gh/run/42",
                         "pull_requests": [{"number": 5}]},
    }
    body = json.dumps(payload).encode()
    resp = client.post("/api/v1/github/webhooks", content=body,
                       headers={"X-GitHub-Event": "workflow_run", "X-Hub-Signature-256": _sign("whsec", body)})
    assert resp.status_code == 200, resp.text
    j = resp.json()
    assert j["matched"] == 1 and j["ci_runs"] == 1 and j["stage"] == "UNIT_TEST" and j["status"] == "passed"

    run = (db.query(CIRun).filter(CIRun.issue_id == issue.id, CIRun.stage == "UNIT_TEST").first())
    assert run is not None and run.status == "passed" and run.commit_sha == "abc123"
    db.refresh(pr)
    assert pr.ci_status == "passed"


def test_workflow_run_failure_maps_to_failed(client, db, repo, make_issue, workspace, platform_app):
    from app.models.ci import CIRun
    repo.workspace_id = workspace.id
    db.add(WorkspaceGitHubInstall(workspace_id=workspace.id, installation_id=777))
    issue = make_issue()
    _link_pr_to_issue(db, repo, issue, number=7)
    payload = {
        "action": "completed", "installation": {"id": 777},
        "repository": {"name": "web", "owner": {"login": "acme"}, "full_name": "acme/web"},
        "workflow_run": {"id": 43, "name": "build", "conclusion": "failure",
                         "head_sha": "def", "pull_requests": [{"number": 7}]},
    }
    body = json.dumps(payload).encode()
    resp = client.post("/api/v1/github/webhooks", content=body,
                       headers={"X-GitHub-Event": "workflow_run", "X-Hub-Signature-256": _sign("whsec", body)})
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "failed"
    run = db.query(CIRun).filter(CIRun.issue_id == issue.id, CIRun.stage == "BUILD").first()
    assert run is not None and run.status == "failed"


def test_workflow_run_no_prs_is_noop(client, db, workspace, platform_app):
    db.add(WorkspaceGitHubInstall(workspace_id=workspace.id, installation_id=777))
    db.flush()
    payload = {
        "action": "completed", "installation": {"id": 777},
        "repository": {"name": "web", "owner": {"login": "acme"}},
        "workflow_run": {"id": 44, "name": "test", "conclusion": "success", "pull_requests": []},
    }
    body = json.dumps(payload).encode()
    resp = client.post("/api/v1/github/webhooks", content=body,
                       headers={"X-GitHub-Event": "workflow_run", "X-Hub-Signature-256": _sign("whsec", body)})
    assert resp.status_code == 200
    assert resp.json()["matched"] == 0


def test_workflow_run_ignores_non_completed(client, db, workspace, platform_app):
    db.add(WorkspaceGitHubInstall(workspace_id=workspace.id, installation_id=777))
    db.flush()
    payload = {"action": "requested", "installation": {"id": 777},
               "repository": {"name": "web", "owner": {"login": "acme"}},
               "workflow_run": {"id": 45, "name": "test", "conclusion": None}}
    body = json.dumps(payload).encode()
    resp = client.post("/api/v1/github/webhooks", content=body,
                       headers={"X-GitHub-Event": "workflow_run", "X-Hub-Signature-256": _sign("whsec", body)})
    assert resp.status_code == 200
    assert "ignored" in resp.json()


# ── on-demand PR reconciliation (backstop for missed webhooks) ────────────────────

def test_reconcile_prs_marks_merged(client, db, repo, make_issue, workspace, platform_app, monkeypatch):
    repo.workspace_id = workspace.id
    repo.github_owner, repo.github_repo = "acme", "web"
    db.add(WorkspaceGitHubInstall(workspace_id=workspace.id, installation_id=777))
    issue = make_issue()
    pr = _link_pr_to_issue(db, repo, issue, number=5, state="open")

    monkeypatch.setattr(github_api, "create_installation_token",
                        lambda *a, **k: {"token": "ghs_x", "expires_at": "2099-01-01T00:00:00Z"})
    monkeypatch.setattr(github_api, "list_pull_requests", lambda *a, **k: [
        {"number": 5, "state": "closed", "merged_at": "2099-01-01T00:00:00Z", "title": "shipped"},
    ])
    resp = client.post(f"/api/v1/repos/{repo.owner.username}/{repo.name}/github/reconcile-prs")
    assert resp.status_code == 200, resp.text
    j = resp.json()
    assert j["updated"] == 1 and j["merged"] == 1
    db.refresh(pr)
    assert pr.state == "merged" and pr.merged_at is not None and pr.title == "shipped"


def test_reconcile_prs_not_linked(client, db, repo, workspace, platform_app):
    repo.workspace_id = workspace.id
    db.add(WorkspaceGitHubInstall(workspace_id=workspace.id, installation_id=777))
    db.flush()
    resp = client.post(f"/api/v1/repos/{repo.owner.username}/{repo.name}/github/reconcile-prs")
    assert resp.status_code == 200
    assert resp.json()["updated"] == 0
