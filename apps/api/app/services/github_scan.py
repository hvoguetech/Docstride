"""Scan a GitHub repo → run recipe (atlas #304 scan input, epic #302).

Fetches the repo's file tree + the *relevant* files via the GitHub REST API (tree + contents) — no
clone, no VM — builds the ``{path: content}`` map, and runs the deterministic detector. Public repos
work without a token; private repos pass an installation token (#306, via
``github_install.installation_token``). Network I/O is isolated here so ``repo_scan.detect_recipe``
stays pure/testable.
"""

from __future__ import annotations

import base64
import logging
from typing import Optional

import httpx

from ..schemas.run_recipe import RunRecipe
from . import repo_scan

logger = logging.getLogger(__name__)

GITHUB_API = "https://api.github.com"
_TIMEOUT = 20.0
_MAX_DEPTH = 3            # don't crawl deep monorepos
_MAX_CONTENT_FILES = 20

# Basenames whose CONTENT the detector parses.
_CONTENT_FILES = {
    "package.json", ".nvmrc", ".env.example", ".env.sample", ".env.template",
    "requirements.txt", "pyproject.toml",
}
# Presence-only markers by basename (detector checks existence, not content).
_BASENAME_MARKERS = {
    "pnpm-lock.yaml", "yarn.lock", "bun.lockb", "package-lock.json",
    "Dockerfile", "docker-compose.yml", "docker-compose.yaml",
    "pom.xml", "build.gradle", "build.gradle.kts", "manage.py",
}
# Presence-only markers that are paths (matched by suffix so monorepo copies count too).
_PATH_MARKERS = {"prisma/schema.prisma", ".devcontainer/devcontainer.json"}


def _headers(token: Optional[str]) -> dict:
    h = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h


def _default_branch(owner: str, repo: str, token: Optional[str]) -> Optional[str]:
    try:
        r = httpx.get(f"{GITHUB_API}/repos/{owner}/{repo}", headers=_headers(token), timeout=_TIMEOUT)
        if r.status_code == 200:
            return r.json().get("default_branch")
    except httpx.HTTPError:
        logger.exception("github_scan: default_branch failed")
    return None


def _tree(owner: str, repo: str, ref: str, token: Optional[str]) -> list[str]:
    try:
        r = httpx.get(f"{GITHUB_API}/repos/{owner}/{repo}/git/trees/{ref}",
                      params={"recursive": "1"}, headers=_headers(token), timeout=_TIMEOUT)
        if r.status_code != 200:
            return []
        return [e["path"] for e in r.json().get("tree", []) if e.get("type") == "blob" and e.get("path")]
    except httpx.HTTPError:
        logger.exception("github_scan: tree failed")
        return []


def _file(owner: str, repo: str, path: str, ref: str, token: Optional[str]) -> Optional[str]:
    try:
        r = httpx.get(f"{GITHUB_API}/repos/{owner}/{repo}/contents/{path}",
                      params={"ref": ref}, headers=_headers(token), timeout=_TIMEOUT)
        if r.status_code != 200:
            return None
        data = r.json()
        if data.get("encoding") == "base64" and data.get("content"):
            return base64.b64decode(data["content"]).decode("utf-8", errors="replace")
        return data.get("content")
    except (httpx.HTTPError, ValueError):
        logger.exception("github_scan: file %s failed", path)
        return None


def _is_marker(path: str) -> bool:
    base = path.split("/")[-1]
    if base in _BASENAME_MARKERS:
        return True
    return any(path == m or path.endswith("/" + m) for m in _PATH_MARKERS)


def fetch_files(owner: str, repo: str, branch: Optional[str] = None,
                token: Optional[str] = None) -> dict[str, str]:
    """Build the ``{path: content}`` map for ``detect_recipe`` from the repo's tree + relevant files.
    Presence markers get ``""`` content (the detector only checks existence); content files are
    fetched (bounded)."""
    ref = branch or _default_branch(owner, repo, token) or "main"
    paths = [p for p in _tree(owner, repo, ref, token) if p.count("/") <= _MAX_DEPTH]
    files: dict[str, str] = {}
    for p in paths:
        if _is_marker(p):
            files[p] = ""
    content_targets = [p for p in paths if p.split("/")[-1] in _CONTENT_FILES]
    for p in content_targets[:_MAX_CONTENT_FILES]:
        c = _file(owner, repo, p, ref, token)
        if c is not None:
            files[p] = c
    return files


def scan_repo(owner: str, repo: str, branch: Optional[str] = None,
              token: Optional[str] = None) -> RunRecipe:
    """Scan a GitHub repo (tree + relevant files) → detected run recipe."""
    files = fetch_files(owner, repo, branch=branch, token=token)
    return repo_scan.detect_recipe(files)
