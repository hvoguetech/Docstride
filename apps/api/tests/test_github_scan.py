"""Tests for the GitHub scan input (atlas #304 scan input, epic #302).

Mocks the GitHub REST calls (repo → default branch, git tree, contents) and checks that fetch_files
builds the right {path: content} map and scan_repo returns the detected recipe.
"""

import base64

from app.services import github_scan


class _FakeResp:
    def __init__(self, status: int, payload: dict):
        self.status_code = status
        self._payload = payload

    def json(self):
        return self._payload


def _b64(s: str) -> str:
    return base64.b64encode(s.encode()).decode()


def _install_fake_github(monkeypatch, tree_paths, contents):
    tree = {"tree": [{"type": "blob", "path": p} for p in tree_paths]}

    def fake_get(url, params=None, headers=None, timeout=None):
        if url.endswith("/repos/o/r"):
            return _FakeResp(200, {"default_branch": "main"})
        if "/git/trees/" in url:
            return _FakeResp(200, tree)
        if "/contents/" in url:
            path = url.split("/contents/", 1)[1]
            if path in contents:
                return _FakeResp(200, {"encoding": "base64", "content": _b64(contents[path])})
            return _FakeResp(404, {})
        return _FakeResp(404, {})

    monkeypatch.setattr(github_scan.httpx, "get", fake_get)


def test_fetch_files_builds_map(monkeypatch):
    _install_fake_github(
        monkeypatch,
        tree_paths=["package.json", "pnpm-lock.yaml", ".env.example", "Dockerfile", "src/index.ts"],
        contents={
            "package.json": '{"dependencies":{"next":"14"},"scripts":{"dev":"next dev","build":"next build"}}',
            ".env.example": "DATABASE_URL=\nAPI_KEY=\n",
        },
    )
    files = github_scan.fetch_files("o", "r")
    # Markers present with empty content; content files fetched.
    assert files["pnpm-lock.yaml"] == "" and files["Dockerfile"] == ""
    assert "next" in files["package.json"]
    assert "DATABASE_URL" in files[".env.example"]
    assert "src/index.ts" not in files  # not a relevant file


def test_scan_repo_returns_recipe(monkeypatch):
    _install_fake_github(
        monkeypatch,
        tree_paths=["package.json", "pnpm-lock.yaml", ".env.example", "Dockerfile"],
        contents={
            "package.json": '{"dependencies":{"next":"14"},"scripts":{"dev":"next dev"}}',
            ".env.example": "DATABASE_URL=\n",
        },
    )
    recipe = github_scan.scan_repo("o", "r")
    assert recipe.project_type == "nextjs"
    assert recipe.package_manager == "pnpm"
    assert recipe.dev == "pnpm run dev"
    assert recipe.port == 3000
    assert "DATABASE_URL" in recipe.env.required
    assert recipe.database.needed is True
    assert any("Dockerfile" in n for n in recipe.notes)


def test_scan_repo_unknown_when_empty(monkeypatch):
    _install_fake_github(monkeypatch, tree_paths=["README.md", "LICENSE"], contents={})
    recipe = github_scan.scan_repo("o", "r")
    assert recipe.project_type == "other"
    assert recipe.confidence <= 0.2
