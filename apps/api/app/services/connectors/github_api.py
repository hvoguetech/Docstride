"""GitHub App API client — JWT minting, installation tokens, repo/PR reads, webhook verify.

Thin httpx wrapper around the GitHub REST endpoints the App flow needs. All network/HTTP
details are isolated here so the routes stay declarative and tests can monkeypatch.

Auth model (no PAT):
  App private key  --RS256 JWT-->  app-level auth (list installations, read an installation)
  app JWT + installation_id  -->  POST /app/installations/{id}/access_tokens  -->  installation token (1h)
  installation token  -->  read repos / PRs / branches the install was granted
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import time
from typing import Optional
from urllib.parse import urlencode

import httpx
from jose import jwt

from ...core.config import settings

logger = logging.getLogger(__name__)

GITHUB_API_BASE = settings.GITHUB_API_BASE.rstrip("/")
_ACCEPT = "application/vnd.github+json"


def install_url(*, app_slug: str, state: str) -> str:
    """The "Install GitHub App" URL the workspace owner is sent to. GitHub redirects
    back to the App's configured callback with ?installation_id=&setup_action=&state=."""
    q = urlencode({"state": state})
    return f"https://github.com/apps/{app_slug}/installations/new?{q}"


def app_jwt(*, app_id: str, private_key: str) -> str:
    """A short-lived (10 min) app-level JWT, RS256-signed with the App private key.
    `iat` is backdated 60s to tolerate clock skew (GitHub rejects future iat)."""
    now = int(time.time())
    claims = {"iat": now - 60, "exp": now + 540, "iss": str(app_id)}
    return jwt.encode(claims, private_key, algorithm="RS256")


def _app_headers(*, app_id: str, private_key: str) -> dict:
    return {"Authorization": f"Bearer {app_jwt(app_id=app_id, private_key=private_key)}",
            "Accept": _ACCEPT, "X-GitHub-Api-Version": "2022-11-28"}


def get_installation(installation_id: int, *, app_id: str, private_key: str) -> Optional[dict]:
    """Read an installation (account login/type, repo selection) using the app JWT."""
    try:
        resp = httpx.get(f"{GITHUB_API_BASE}/app/installations/{installation_id}",
                         headers=_app_headers(app_id=app_id, private_key=private_key), timeout=20.0)
        if resp.status_code != 200:
            logger.warning("github get_installation %s → %s", installation_id, resp.status_code)
            return None
        return resp.json()
    except (httpx.HTTPError, ValueError):
        logger.exception("github get_installation failed")
        return None


def create_installation_token(installation_id: int, *, app_id: str, private_key: str
                              ) -> Optional[dict]:
    """Mint a ~1h installation access token. Returns {token, expires_at, ...} or None."""
    try:
        resp = httpx.post(
            f"{GITHUB_API_BASE}/app/installations/{installation_id}/access_tokens",
            headers=_app_headers(app_id=app_id, private_key=private_key), timeout=20.0,
        )
        if resp.status_code not in (200, 201):
            logger.warning("github create_installation_token %s → %s: %s",
                           installation_id, resp.status_code, resp.text[:200])
            return None
        return resp.json()
    except (httpx.HTTPError, ValueError):
        logger.exception("github create_installation_token failed")
        return None


def _token_headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}", "Accept": _ACCEPT,
            "X-GitHub-Api-Version": "2022-11-28"}


def list_installation_repositories(token: str, *, limit: int = 500) -> list[dict]:
    """List repositories the installation was granted (paginated). Returns the raw
    GitHub repo objects (full_name, name, owner, default_branch, private, html_url, …)."""
    out: list[dict] = []
    page = 1
    try:
        while len(out) < limit:
            resp = httpx.get(
                f"{GITHUB_API_BASE}/installation/repositories",
                headers=_token_headers(token),
                params={"per_page": 100, "page": page}, timeout=20.0,
            )
            if resp.status_code != 200:
                logger.warning("github list_installation_repositories → %s", resp.status_code)
                break
            data = resp.json()
            repos = data.get("repositories", [])
            out.extend(repos)
            if len(repos) < 100:
                break
            page += 1
    except (httpx.HTTPError, ValueError):
        logger.exception("github list_installation_repositories failed")
    return out[:limit]


def list_pull_requests(token: str, owner: str, repo: str, *, state: str = "open",
                       limit: int = 50) -> list[dict]:
    """List PRs for a repo using the installation token."""
    try:
        resp = httpx.get(
            f"{GITHUB_API_BASE}/repos/{owner}/{repo}/pulls",
            headers=_token_headers(token),
            params={"state": state, "per_page": min(limit, 100), "sort": "updated",
                    "direction": "desc"}, timeout=20.0,
        )
        if resp.status_code != 200:
            logger.warning("github list_pull_requests %s/%s → %s", owner, repo, resp.status_code)
            return []
        return resp.json()[:limit]
    except (httpx.HTTPError, ValueError):
        logger.exception("github list_pull_requests failed")
        return []


def create_pull_request(token: str, owner: str, repo: str, *, head: str, base: str,
                        title: str, body: str = "") -> Optional[dict]:
    """Open a PR ``head`` → ``base`` using the installation token. Returns the PR object
    ({html_url, number, ...}) or None. If a PR for ``head`` already exists, returns that one."""
    try:
        resp = httpx.post(
            f"{GITHUB_API_BASE}/repos/{owner}/{repo}/pulls",
            headers=_token_headers(token),
            json={"title": title, "head": head, "base": base, "body": body}, timeout=20.0,
        )
        if resp.status_code == 201:
            return resp.json()
        # 422 = a PR for this head already exists — return the existing open one.
        if resp.status_code == 422:
            existing = list_pull_requests(token, owner, repo, state="open", limit=100)
            for pr in existing:
                if (pr.get("head") or {}).get("ref") == head:
                    return pr
        logger.warning("github create_pull_request %s/%s → %s", owner, repo, resp.status_code)
        return None
    except (httpx.HTTPError, ValueError):
        logger.exception("github create_pull_request failed")
        return None


def list_branches(token: str, owner: str, repo: str, *, limit: int = 100) -> list[dict]:
    """List branches for a repo using the installation token."""
    try:
        resp = httpx.get(
            f"{GITHUB_API_BASE}/repos/{owner}/{repo}/branches",
            headers=_token_headers(token),
            params={"per_page": min(limit, 100)}, timeout=20.0,
        )
        if resp.status_code != 200:
            logger.warning("github list_branches %s/%s → %s", owner, repo, resp.status_code)
            return []
        return resp.json()[:limit]
    except (httpx.HTTPError, ValueError):
        logger.exception("github list_branches failed")
        return []


def get_default_branch(token: str, owner: str, repo: str) -> Optional[str]:
    """The repo's default branch name (installation token)."""
    try:
        resp = httpx.get(f"{GITHUB_API_BASE}/repos/{owner}/{repo}",
                         headers=_token_headers(token), timeout=20.0)
        if resp.status_code != 200:
            return None
        return resp.json().get("default_branch")
    except (httpx.HTTPError, ValueError):
        logger.exception("github get_default_branch %s/%s failed", owner, repo)
        return None


def get_repo_tree(token: str, owner: str, repo: str, ref: str = "") -> list[dict]:
    """Recursively list a repo's files (blobs) at ``ref`` (default branch if empty).
    Returns [{path, size, sha}] for blob entries only. Used to enumerate source files
    for the code index."""
    branch = ref or get_default_branch(token, owner, repo)
    if not branch:
        return []
    try:
        resp = httpx.get(f"{GITHUB_API_BASE}/repos/{owner}/{repo}/git/trees/{branch}",
                         headers=_token_headers(token), params={"recursive": "1"}, timeout=30.0)
        if resp.status_code != 200:
            logger.warning("github get_repo_tree %s/%s@%s → %s", owner, repo, branch, resp.status_code)
            return []
        tree = resp.json().get("tree") or []
        return [{"path": t.get("path"), "size": t.get("size") or 0, "sha": t.get("sha")}
                for t in tree if t.get("type") == "blob" and t.get("path")]
    except (httpx.HTTPError, ValueError):
        logger.exception("github get_repo_tree %s/%s failed", owner, repo)
        return []


def get_file_content(token: str, owner: str, repo: str, path: str, *, max_bytes: int = 60000) -> Optional[str]:
    """Fetch and decode a text file from a repo (installation token). Returns None if the
    file is missing, too large, or binary. Used to read dependency manifests for stack
    extraction."""
    import base64
    try:
        resp = httpx.get(
            f"{GITHUB_API_BASE}/repos/{owner}/{repo}/contents/{path}",
            headers=_token_headers(token), timeout=20.0,
        )
        if resp.status_code != 200:
            return None
        data = resp.json()
        if data.get("encoding") != "base64" or not data.get("content"):
            return None
        if int(data.get("size") or 0) > max_bytes:
            return None
        raw = base64.b64decode(data["content"])
        return raw.decode("utf-8", errors="replace")
    except (httpx.HTTPError, ValueError, KeyError):
        logger.exception("github get_file_content %s/%s:%s failed", owner, repo, path)
        return None


def get_file_sha(token: str, owner: str, repo: str, path: str, *, ref: str = "") -> Optional[str]:
    """The blob SHA of a file (needed to update it via the contents API), or None if absent."""
    try:
        resp = httpx.get(f"{GITHUB_API_BASE}/repos/{owner}/{repo}/contents/{path}",
                         params={"ref": ref} if ref else None, headers=_token_headers(token), timeout=20.0)
        if resp.status_code != 200:
            return None
        data = resp.json()
        return data.get("sha") if isinstance(data, dict) else None
    except (httpx.HTTPError, ValueError):
        logger.exception("github get_file_sha %s/%s:%s failed", owner, repo, path)
        return None


def put_file(token: str, owner: str, repo: str, path: str, *, content: str, message: str,
             branch: str, sha: Optional[str] = None) -> dict:
    """Create or update a text file in one commit (contents API). Returns GitHub's response
    ({content: {sha,…}, commit: {sha, html_url,…}}). Raises httpx.HTTPStatusError on failure.
    Needs the GitHub App's Contents permission set to Read & write."""
    import base64
    body = {"message": message, "content": base64.b64encode(content.encode("utf-8")).decode(), "branch": branch}
    if sha:
        body["sha"] = sha
    resp = httpx.put(f"{GITHUB_API_BASE}/repos/{owner}/{repo}/contents/{path}",
                     json=body, headers=_token_headers(token), timeout=30.0)
    resp.raise_for_status()
    return resp.json()


def verify_webhook_signature(secret: str, body: bytes, signature_header: Optional[str]) -> bool:
    """Verify GitHub's X-Hub-Signature-256 (HMAC-SHA256 of the raw body) in constant time."""
    if not secret or not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header)


# ── OAuth App ("Connect with GitHub") ───────────────────────────────────────

GITHUB_OAUTH_AUTHORIZE_URL = "https://github.com/login/oauth/authorize"
GITHUB_OAUTH_TOKEN_URL = "https://github.com/login/oauth/access_token"


def oauth_authorize_url(*, client_id: str, redirect_uri: str, state: str, scopes: str) -> str:
    """The "Connect with GitHub" URL the workspace owner is sent to."""
    q = urlencode({"client_id": client_id or "", "redirect_uri": redirect_uri,
                   "scope": (scopes or "").replace(",", " "), "state": state})
    return f"{GITHUB_OAUTH_AUTHORIZE_URL}?{q}"


def exchange_oauth_code(code: str, *, client_id: str, client_secret: str,
                        redirect_uri: str) -> Optional[dict]:
    """Exchange an OAuth code for a user access token. Returns parsed JSON
    ({access_token, scope, token_type}) or None on failure."""
    try:
        resp = httpx.post(
            GITHUB_OAUTH_TOKEN_URL,
            data={"client_id": client_id, "client_secret": client_secret,
                  "code": code, "redirect_uri": redirect_uri},
            headers={"Accept": "application/json"}, timeout=20.0,
        )
        data = resp.json()
    except (httpx.HTTPError, ValueError):
        logger.exception("github oauth token exchange failed")
        return None
    if not data.get("access_token"):
        logger.warning("github oauth token exchange: no access_token (%s)", data.get("error"))
        return None
    return data


def get_authenticated_user(token: str) -> Optional[dict]:
    """GET /user with a user token — identifies the OAuth connection (login, id)."""
    try:
        resp = httpx.get(f"{GITHUB_API_BASE}/user", headers=_token_headers(token), timeout=20.0)
        if resp.status_code != 200:
            return None
        return resp.json()
    except (httpx.HTTPError, ValueError):
        logger.exception("github get_authenticated_user failed")
        return None


def list_user_repositories(token: str, *, limit: int = 500) -> list[dict]:
    """List repos the authenticated user can access (OAuth path). Paginated."""
    out: list[dict] = []
    page = 1
    try:
        while len(out) < limit:
            resp = httpx.get(
                f"{GITHUB_API_BASE}/user/repos",
                headers=_token_headers(token),
                params={"per_page": 100, "page": page, "sort": "updated",
                        "affiliation": "owner,collaborator,organization_member"},
                timeout=20.0,
            )
            if resp.status_code != 200:
                logger.warning("github list_user_repositories → %s", resp.status_code)
                break
            batch = resp.json()
            out.extend(batch)
            if len(batch) < 100:
                break
            page += 1
    except (httpx.HTTPError, ValueError):
        logger.exception("github list_user_repositories failed")
    return out[:limit]
