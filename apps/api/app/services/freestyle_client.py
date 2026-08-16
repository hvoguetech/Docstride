"""Freestyle client — provision a live preview via the standalone ``freestyle-svc`` (atlas #259).

Freestyle's SDK is Node, so the real integration lives in the ``freestyle-svc`` service (see
``freestyle-svc/`` → the current ``freestyle`` SDK: a persistent VM whose domain serves the app).
This Python client just calls that service's HTTP API — so we never guess Freestyle's API from
Python, and the Freestyle route is **decoupled from the E2B orchestrator** (it needs only
``FREESTYLE_SERVICE_URL`` + its secret, not ``ORCHESTRATOR_URL``).

Enabled when ``FREESTYLE_SERVICE_URL`` is set (the service holds the real FREESTYLE_API_KEY);
disabled → no-op. ``create_preview → {env_id, preview_url}`` is the contract the rest depends on.
"""

from __future__ import annotations

import json
import logging
import urllib.request
from typing import Optional

from ..core.config import settings

logger = logging.getLogger(__name__)


def is_enabled() -> bool:
    return bool(settings.FREESTYLE_SERVICE_URL)


def _api(method: str, path: str, body: Optional[dict] = None, timeout: float = 60.0) -> Optional[dict]:
    url = settings.FREESTYLE_SERVICE_URL.rstrip("/") + path
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if settings.FREESTYLE_SERVICE_SECRET:
        headers["Authorization"] = f"Bearer {settings.FREESTYLE_SERVICE_SECRET}"
    try:
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode() or "{}")
    except Exception as e:
        logger.error("freestyle_client %s %s failed: %s", method, path, e)
        return None


def create_preview(*, repo_url: Optional[str] = None, starter: Optional[str] = None,
                   env: Optional[dict] = None, brief: Optional[str] = None,
                   run_id: Optional[str] = None, project_type: Optional[str] = None,
                   run_recipe: Optional[dict] = None, git_token: Optional[str] = None) -> Optional[dict]:
    """Provision a live preview VM (via freestyle-svc) and return ``{env_id, preview_url}`` —
    ``env_id`` is the Freestyle vmId (the stable preview handle), ``preview_url`` is its live domain.
    Supply EITHER ``repo_url`` (clone an existing repo) OR ``starter`` (greenfield scaffold from a
    baked template, e.g. ``vite-react-supabase`` — atlas #590). ``run_recipe`` (atlas #304/#305), when
    provided, drives the VM runtimes/subdir/install/build/dev/port/migrate; absent → the ``project_type``
    + stack-defaults path (unchanged). The service returns the URL immediately (the domain exists before
    the app boots); readiness is polled via ``status``. ``None`` when disabled / on failure."""
    if not is_enabled():
        logger.info("freestyle_client: FREESTYLE_SERVICE_URL unset — preview env is a no-op")
        return None
    if not repo_url and not starter:
        logger.error("freestyle_client.create_preview: one of repo_url / starter is required")
        return None
    body: dict = {"projectType": project_type, "env": env or {},
                  "brief": brief, "runId": run_id, "gitToken": git_token}
    if repo_url:
        body["repoUrl"] = repo_url
    if starter:
        body["starter"] = starter
    if run_recipe:
        body["runRecipe"] = run_recipe
    resp = _api("POST", "/preview", body)
    if not resp or not resp.get("previewUrl"):
        return None
    return {"env_id": resp.get("id") or resp.get("vmId"), "preview_url": resp.get("previewUrl")}


def status(env_id: str) -> Optional[dict]:
    """In-VM boot progress for a preview: ``{state, ready, log}`` (state ∈ booting/ready/failed)."""
    if not is_enabled() or not env_id:
        return None
    return _api("GET", f"/preview/{env_id}/status", timeout=15.0)


def preview_alive(env_id: str) -> Optional[dict]:
    """Is a previously-provisioned preview VM still alive/reusable (#308 warm-VM reuse)? Returns
    ``{alive, preview_url}`` or ``None`` on error/disabled."""
    if not is_enabled() or not env_id:
        return None
    resp = _api("GET", f"/preview/{env_id}/alive", timeout=15.0)
    if resp is None:
        return None
    return {"alive": bool(resp.get("alive")), "preview_url": resp.get("previewUrl")}


def promote(env_id: str, *, branch: str, message: str,
            git_token: Optional[str] = None) -> Optional[dict]:
    """Commit + push a branch from the preview VM (the promote-to-PR gate). Routes through
    freestyle-svc, which pushes the branch; the PR itself is opened by the API's GitHub layer."""
    if not is_enabled() or not env_id:
        return None
    resp = _api("POST", f"/preview/{env_id}/commit-push",
                {"branch": branch, "message": message, "gitToken": git_token})
    if resp is None:
        return None
    return {"branch": resp.get("branch") or branch, "pushed": bool(resp.get("pushed")),
            "pr_url": resp.get("prUrl") or resp.get("url")}


def teardown(env_id: str) -> bool:
    """Destroy a preview VM (on spec done / cleanup)."""
    if not is_enabled() or not env_id:
        return False
    return _api("DELETE", f"/preview/{env_id}") is not None


def run_commands(*, repo_url: str, commands: list[str], env: Optional[dict] = None,
                 git_token: Optional[str] = None, subdir: Optional[str] = None,
                 timeout_ms_per_command: Optional[int] = None,
                 http_timeout: float = 900.0) -> Optional[dict]:
    """One-shot command runner (atlas #332 — migration Transfer): clone ``repo_url`` in a fresh
    ephemeral VM, run ``commands`` in order (each its own exec), tear the VM down, and return
    ``{ok, vmId, results:[{command, stdout, stderr, exitCode}]}``. Synchronous — the whole job runs
    before the response, so a long ``http_timeout`` is used. ``None`` when disabled / transport error."""
    if not is_enabled():
        logger.info("freestyle_client: FREESTYLE_SERVICE_URL unset — run_commands is a no-op")
        return None
    body: dict = {"repoUrl": repo_url, "commands": commands, "env": env or {}, "gitToken": git_token}
    if subdir:
        body["subdir"] = subdir
    if timeout_ms_per_command:
        body["timeoutMsPerCommand"] = timeout_ms_per_command
    return _api("POST", "/exec", body, timeout=http_timeout)


def run_agent_turn(*, user_prompt: str, system_prompt: str, anthropic_api_key: str,
                   anthropic_base_url: Optional[str] = None,
                   model: Optional[str] = None, repo_url: Optional[str] = None,
                   git_token: Optional[str] = None, ref: Optional[str] = None,
                   subdir: Optional[str] = None, extra_repos: Optional[list] = None,
                   allowed_tools: Optional[list] = None, execute_allow: Optional[list] = None,
                   mcp_servers: Optional[dict] = None, max_turns: Optional[int] = None,
                   reuse_vm_id: Optional[str] = None, session_id: Optional[str] = None,
                   keep_warm: bool = False, timeout_ms: Optional[int] = None,
                   run_id: Optional[str] = None, skills: Optional[list] = None,
                   forced_skill_slugs: Optional[list] = None,
                   http_timeout: float = 900.0) -> Optional[dict]:
    """Run ONE spec-writer agent turn inside a Freestyle VM (atlas #478) via freestyle-svc
    ``POST /agent/run`` — the Claude Agent SDK executes IN the VM (where the repo checkout + tools
    live), not here. Returns ``{ok, vmId, spec, frames, error}`` (``vmId`` is returned so the caller
    can warm-reuse the VM on the next turn), or ``None`` when disabled / on transport error.

    Synchronous (one turn) → a long ``http_timeout``. Secrets (``anthropic_api_key``, ``git_token``,
    and any tracker tokens embedded in ``mcp_servers`` headers) travel in the JSON body, never the URL.
    ``mcp_servers`` are remote-http MCP configs the VM driver hands to the SDK (the in-process
    ``emit_spec`` tool is added in-VM)."""
    if not is_enabled():
        logger.info("freestyle_client: FREESTYLE_SERVICE_URL unset — run_agent_turn is a no-op")
        return None
    body: dict = {
        "userPrompt": user_prompt, "systemPrompt": system_prompt,
        "anthropicApiKey": anthropic_api_key, "anthropicBaseUrl": anthropic_base_url, "model": model,
        "repoUrl": repo_url, "gitToken": git_token, "ref": ref, "subdir": subdir,
        # Additional repos to clone + scan (atlas #502) — normalized to the service's camelCase.
        "extraRepos": ([{"repoUrl": r.get("repo_url"), "gitToken": r.get("git_token"),
                         "ref": r.get("ref"), "label": r.get("label")} for r in extra_repos]
                       if extra_repos else None),
        "allowedTools": allowed_tools, "executeAllow": execute_allow,
        "mcpServers": mcp_servers or {},
        "maxTurns": max_turns, "reuseVmId": reuse_vm_id, "sessionId": session_id,
        "keepWarm": keep_warm, "timeoutMs": timeout_ms, "runId": run_id,
        # Skills for THIS run (atlas #634). ``skills`` = ALL active workspace skills (the available
        # set: {slug, name, description, skillMd}) → catalog + files the agent can Read on demand.
        # ``forcedSkillSlugs`` = the chat-selected ones, injected in full ("apply these").
        "skills": skills,
        "forcedSkillSlugs": forced_skill_slugs,
    }
    # Drop None so the service applies its own defaults (mirrors the TS AgentRunInput optionals).
    body = {k: v for k, v in body.items() if v is not None}
    return _api("POST", "/agent/run", body, timeout=http_timeout)
