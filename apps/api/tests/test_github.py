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
from app.models.github_integration import WorkspaceGitHubConfig, WorkspaceGitHubInstall
from app.services import github_install
from app.services.connectors import github_api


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
