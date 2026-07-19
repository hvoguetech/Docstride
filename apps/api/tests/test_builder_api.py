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
    monkeypatch.setattr(github_scan, "scan_repo",
                        lambda o, r, branch=None, token=None: RunRecipe(
                            project_type="nextjs", dev="npm run dev", package_manager="npm", confidence=0.9))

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
