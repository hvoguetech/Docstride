"""Tests for the builder attach-repo endpoints (atlas #302, epic slice).

Covers the feature-flag gate (off → 404, the isolation guarantee), the stateless scan, and connect
persisting a ConnectedRepo carrying the detected recipe.
"""

from app.core.config import settings
from app.models.connected_repo import ConnectedRepo
from app.schemas.run_recipe import RunRecipe
from app.services import github_scan


def test_scan_disabled_returns_404(client, monkeypatch):
    monkeypatch.setattr(settings, "BUILDER_ATTACH_REPO_ENABLED", False)
    r = client.post("/api/v1/builder/scan", json={"github_owner": "o", "github_repo": "r"})
    assert r.status_code == 404


def test_scan_enabled_returns_recipe(client, monkeypatch):
    monkeypatch.setattr(settings, "BUILDER_ATTACH_REPO_ENABLED", True)
    monkeypatch.setattr(github_scan, "scan_repo",
                        lambda o, r, branch=None, token=None: RunRecipe(project_type="nextjs", dev="npm run dev", confidence=0.9))
    r = client.post("/api/v1/builder/scan", json={"github_owner": "o", "github_repo": "r"})
    assert r.status_code == 200, r.text
    assert r.json()["project_type"] == "nextjs"
    assert r.json()["dev"] == "npm run dev"


def test_connect_persists_connected_repo(client, db, repo, owner, monkeypatch):
    monkeypatch.setattr(settings, "BUILDER_ATTACH_REPO_ENABLED", True)
    repo.github_owner = "acme"
    repo.github_repo = "widgets"
    db.flush()
    monkeypatch.setattr(github_scan, "fetch_files", lambda o, r, branch=None, token=None: {
        "package.json": '{"dependencies":{"next":"14"},"scripts":{"dev":"next dev"}}'})

    r = client.post("/api/v1/builder/connect", json={"owner": owner.username, "repo": repo.name})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["recipe"]["project_type"] == "nextjs"
    assert body["confidence"] == 0.9

    cr = db.query(ConnectedRepo).filter(ConnectedRepo.repository_id == repo.id).first()
    assert cr is not None
    assert cr.scan_status == "detected"
    assert cr.github_full_name == "acme/widgets"
    assert cr.run_recipe["dev"] == "npm run dev"


def test_connect_disabled_returns_404(client, monkeypatch):
    monkeypatch.setattr(settings, "BUILDER_ATTACH_REPO_ENABLED", False)
    r = client.post("/api/v1/builder/connect", json={"owner": "x", "repo": "y"})
    assert r.status_code == 404


def test_promote_pushes_and_opens_pr(client, db, repo, owner, monkeypatch):
    monkeypatch.setattr(settings, "BUILDER_ATTACH_REPO_ENABLED", True)
    repo.github_owner = "acme"
    repo.github_repo = "widgets"
    db.flush()
    db.add(ConnectedRepo(repository_id=repo.id, active_vm_id="vm-123",
                         run_recipe={"project_type": "nextjs"}, github_full_name="acme/widgets",
                         default_branch="main"))
    db.flush()

    from app.api import builder
    from app.services import freestyle_client
    from app.services.connectors import github_api
    monkeypatch.setattr(builder, "_installation_token", lambda db_, repository: "tok-xyz")
    monkeypatch.setattr(freestyle_client, "promote",
                        lambda vmid, **kw: {"pushed": True, "branch": kw["branch"]})
    monkeypatch.setattr(github_api, "create_pull_request",
                        lambda token, o, r, **kw: {"html_url": "https://github.com/acme/widgets/pull/7"})

    resp = client.post("/api/v1/builder/promote", json={"owner": owner.username, "repo": repo.name})
    assert resp.status_code == 200, resp.text
    assert resp.json()["pushed"] is True
    assert resp.json()["pr_url"] == "https://github.com/acme/widgets/pull/7"


def test_installed_repos_lists_when_installed(client, repo, owner, monkeypatch):
    monkeypatch.setattr(settings, "BUILDER_ATTACH_REPO_ENABLED", True)
    from app.api import builder
    from app.services.connectors import github_api
    monkeypatch.setattr(builder, "_installation_token", lambda db_, repository: "tok")
    monkeypatch.setattr(github_api, "list_installation_repositories",
                        lambda token, limit=300: [{"full_name": "acme/a", "private": True,
                                                    "default_branch": "main", "html_url": "u"}])
    r = client.get(f"/api/v1/builder/installed-repos?owner={owner.username}&repo={repo.name}")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["installed"] is True
    assert body["repos"][0]["full_name"] == "acme/a"
    assert body["repos"][0]["private"] is True


def test_installed_repos_no_install(client, repo, owner, monkeypatch):
    monkeypatch.setattr(settings, "BUILDER_ATTACH_REPO_ENABLED", True)
    from app.api import builder
    monkeypatch.setattr(builder, "_installation_token", lambda db_, repository: None)
    r = client.get(f"/api/v1/builder/installed-repos?owner={owner.username}&repo={repo.name}")
    assert r.status_code == 200
    assert r.json() == {"installed": False, "repos": []}


def test_attach_sets_coords_and_scans(client, db, repo, owner, monkeypatch):
    monkeypatch.setattr(settings, "BUILDER_ATTACH_REPO_ENABLED", True)
    monkeypatch.setattr(github_scan, "fetch_files", lambda o, r, branch=None, token=None: {
        "package.json": '{"dependencies":{"next":"14"},"scripts":{"dev":"next dev"}}'})
    r = client.post("/api/v1/builder/attach", json={
        "owner": owner.username, "repo": repo.name,
        "github_full_name": "https://github.com/acme/widgets.git"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["github_full_name"] == "acme/widgets"
    assert body["recipe"]["project_type"] == "nextjs"
    db.refresh(repo)
    assert repo.github_owner == "acme" and repo.github_repo == "widgets"
    cr = db.query(ConnectedRepo).filter(ConnectedRepo.repository_id == repo.id).first()
    assert cr is not None and cr.github_full_name == "acme/widgets"


def test_preview_reuses_warm_vm(client, db, repo, owner, monkeypatch):
    monkeypatch.setattr(settings, "BUILDER_ATTACH_REPO_ENABLED", True)
    db.add(ConnectedRepo(repository_id=repo.id, active_vm_id="vm-warm",
                         run_recipe={"project_type": "nextjs"}))
    db.flush()
    from app.api import builder
    from app.services import freestyle_client, preview_provisioning
    monkeypatch.setattr(builder, "_installation_token", lambda db_, r: None)
    monkeypatch.setattr(freestyle_client, "preview_alive",
                        lambda env_id: {"alive": True, "preview_url": "https://preview-vm-warm.style.dev"})

    def _no_provision(*a, **k):
        raise AssertionError("should reuse the warm VM, not provision")
    monkeypatch.setattr(preview_provisioning, "provision_preview", _no_provision)

    r = client.post("/api/v1/builder/preview", json={"owner": owner.username, "repo": repo.name})
    assert r.status_code == 200, r.text
    assert r.json()["reused"] is True
    assert r.json()["preview_url"] == "https://preview-vm-warm.style.dev"


def test_preview_provisions_when_vm_dead(client, db, repo, owner, monkeypatch):
    monkeypatch.setattr(settings, "BUILDER_ATTACH_REPO_ENABLED", True)
    db.add(ConnectedRepo(repository_id=repo.id, active_vm_id="vm-dead",
                         run_recipe={"project_type": "nextjs"}))
    db.flush()
    from app.api import builder
    from app.services import freestyle_client, preview_provisioning
    monkeypatch.setattr(builder, "_installation_token", lambda db_, r: None)
    monkeypatch.setattr(freestyle_client, "preview_alive", lambda env_id: {"alive": False, "preview_url": None})
    monkeypatch.setattr(preview_provisioning, "provision_preview",
                        lambda db_, repository, **kw: {"preview_url": "https://preview-new.style.dev",
                                                       "freestyle_env_id": "vm-new"})

    r = client.post("/api/v1/builder/preview", json={"owner": owner.username, "repo": repo.name})
    assert r.status_code == 200, r.text
    assert r.json()["reused"] is False
    assert r.json()["preview_url"] == "https://preview-new.style.dev"


def test_env_set_get_and_encrypted(client, db, repo, owner, monkeypatch):
    monkeypatch.setattr(settings, "BUILDER_ATTACH_REPO_ENABLED", True)
    db.add(ConnectedRepo(repository_id=repo.id, run_recipe={"project_type": "nextjs"}))
    db.flush()

    r = client.post("/api/v1/builder/env", json={
        "owner": owner.username, "repo": repo.name, "values": {"STRIPE_KEY": "sk_test", "API_URL": "https://x"}})
    assert r.status_code == 200, r.text
    assert r.json()["keys"] == ["API_URL", "STRIPE_KEY"]

    r2 = client.get(f"/api/v1/builder/env?owner={owner.username}&repo={repo.name}")
    assert r2.json()["keys"] == ["API_URL", "STRIPE_KEY"]   # names only

    cr = db.query(ConnectedRepo).filter(ConnectedRepo.repository_id == repo.id).first()
    assert cr.env_values_enc and "sk_test" not in cr.env_values_enc  # stored encrypted


def test_env_merge_and_delete(client, db, repo, owner, monkeypatch):
    monkeypatch.setattr(settings, "BUILDER_ATTACH_REPO_ENABLED", True)
    db.add(ConnectedRepo(repository_id=repo.id, run_recipe={"x": 1}))
    db.flush()
    client.post("/api/v1/builder/env", json={"owner": owner.username, "repo": repo.name,
                                             "values": {"A": "1", "B": "2"}})
    r = client.post("/api/v1/builder/env", json={"owner": owner.username, "repo": repo.name,
                                                 "values": {"B": "", "C": "3"}})  # "" deletes B
    assert r.json()["keys"] == ["A", "C"]


def test_preview_injects_stored_env(client, db, repo, owner, monkeypatch):
    monkeypatch.setattr(settings, "BUILDER_ATTACH_REPO_ENABLED", True)
    db.add(ConnectedRepo(repository_id=repo.id, run_recipe={"project_type": "nextjs"}))
    db.flush()
    client.post("/api/v1/builder/env", json={"owner": owner.username, "repo": repo.name,
                                             "values": {"STRIPE_KEY": "sk"}})
    from app.api import builder
    from app.services import preview_provisioning
    monkeypatch.setattr(builder, "_installation_token", lambda db_, r: None)
    captured: dict = {}

    def fake_provision(db_, repository, **kw):
        captured.update(kw)
        return {"preview_url": "https://preview-x.style.dev", "freestyle_env_id": "vm-x"}
    monkeypatch.setattr(preview_provisioning, "provision_preview", fake_provision)

    r = client.post("/api/v1/builder/preview", json={"owner": owner.username, "repo": repo.name})
    assert r.status_code == 200, r.text
    assert captured["extra_env"] == {"STRIPE_KEY": "sk"}


def test_env_disabled_404(client, monkeypatch):
    monkeypatch.setattr(settings, "BUILDER_ATTACH_REPO_ENABLED", False)
    assert client.get("/api/v1/builder/env?owner=x&repo=y").status_code == 404
    assert client.post("/api/v1/builder/env",
                       json={"owner": "x", "repo": "y", "values": {}}).status_code == 404


def test_installed_repos_disabled_404(client, monkeypatch):
    monkeypatch.setattr(settings, "BUILDER_ATTACH_REPO_ENABLED", False)
    r = client.get("/api/v1/builder/installed-repos?owner=x&repo=y")
    assert r.status_code == 404


def test_promote_requires_active_vm(client, db, repo, owner, monkeypatch):
    monkeypatch.setattr(settings, "BUILDER_ATTACH_REPO_ENABLED", True)
    repo.github_owner = "acme"
    repo.github_repo = "widgets"
    db.flush()
    db.add(ConnectedRepo(repository_id=repo.id, run_recipe={"x": 1}))  # no active_vm_id
    db.flush()
    resp = client.post("/api/v1/builder/promote", json={"owner": owner.username, "repo": repo.name})
    assert resp.status_code == 400
