"""MCP server for AI-Enabled Git Project Management.

Exposes the agent development loop as typed MCP tools so any MCP-capable agent can
drive spec work without hand-rolling HTTP. Each tool is a thin, typed wrapper over an
existing FastAPI endpoint (auth + gates + enforcement all stay server-side).

Run as stdio (local agents / Claude Code via .mcp.json):
    python apps/mcp/server.py

Run as streamable-HTTP (hosted, for remote agents):
    MCP_TRANSPORT=streamable-http python apps/mcp/server.py

Config (env):
    GPM_API_URL   base API URL                      (default http://localhost:4000)
    GPM_API_KEY   agent API key (gpc_...)            POST /repos/{owner}/{repo}/tasks/api-key
    GPM_OWNER     default repository owner           (optional; tools accept owner too)
    GPM_REPO      default repository name            (optional; tools accept repo too)
    MCP_TRANSPORT stdio | streamable-http | sse      (default stdio)
"""

from __future__ import annotations

import os
from typing import Any, Optional

import httpx
from mcp.server.fastmcp import FastMCP

API_URL = os.environ.get("GPM_API_URL", "http://localhost:4000").rstrip("/")
API_KEY = os.environ.get("GPM_API_KEY", "")
DEFAULT_OWNER = os.environ.get("GPM_OWNER", "")
DEFAULT_REPO = os.environ.get("GPM_REPO", "")

# DNS-rebinding protection is decided inside FastMCP.__init__ from the host arg, so the
# hosted-transport config (bind host/port + disabling the localhost-only Host check) MUST
# be passed to the CONSTRUCTOR — mutating mcp.settings.* afterwards is too late and the
# public Host header gets rejected with HTTP 421.
_TRANSPORT = os.environ.get("MCP_TRANSPORT", "stdio")
_fastmcp_kwargs: dict = {}
if _TRANSPORT in ("streamable-http", "sse"):
    _fastmcp_kwargs["host"] = "0.0.0.0"
    _fastmcp_kwargs["port"] = int(os.environ.get("PORT", "8000"))
    try:
        from mcp.server.transport_security import TransportSecuritySettings
        # Hosted behind Railway's edge and guarded by the API-key layer, so the
        # localhost DNS-rebinding check (which 421s the public Host header) is disabled.
        _fastmcp_kwargs["transport_security"] = TransportSecuritySettings(
            enable_dns_rebinding_protection=False
        )
    except Exception:
        pass  # a non-localhost host alone already makes the SDK skip the check

mcp = FastMCP("gpm-agent", **_fastmcp_kwargs)


# ── transport helpers ─────────────────────────────────────────────────────────


def _repo(owner: str, repo: str) -> tuple[str, str]:
    o, r = owner or DEFAULT_OWNER, repo or DEFAULT_REPO
    if not o or not r:
        raise ValueError(
            "owner and repo are required — set GPM_OWNER/GPM_REPO or pass them explicitly"
        )
    return o, r


def _request(method: str, path: str, *, params: Optional[dict] = None, json: Optional[dict] = None) -> Any:
    """Call the FastAPI backend. Returns parsed JSON on success, or a structured
    {error, status, detail} dict on a 4xx/5xx so the agent gets the gate's reason
    (e.g. unmet acceptance criteria) rather than an opaque failure."""
    headers = {"Content-Type": "application/json"}
    if API_KEY:
        # The backend recognizes agent API keys (gpc_…) ONLY via the X-API-Key header
        # (get_current_user_or_api_key). A gpc_ key sent as a Bearer token is treated as
        # a JWT, fails to decode, and 401s. A real JWT still goes via Authorization.
        if API_KEY.startswith("gpc_"):
            headers["X-API-Key"] = API_KEY
        else:
            headers["Authorization"] = f"Bearer {API_KEY}"
    # Drop None values from bodies so optional fields use server defaults.
    body = {k: v for k, v in json.items() if v is not None} if json else None
    try:
        with httpx.Client(base_url=f"{API_URL}/api/v1", headers=headers, timeout=30.0) as client:
            resp = client.request(method, path, params=params, json=body)
    except httpx.HTTPError as e:
        return {"error": True, "status": None, "detail": f"Could not reach API at {API_URL}: {e}"}
    if resp.status_code >= 400:
        try:
            detail = resp.json().get("detail")
        except Exception:
            detail = resp.text
        return {"error": True, "status": resp.status_code, "detail": detail}
    if resp.status_code == 204 or not resp.content:
        return {"ok": True}
    return resp.json()


# ── tools: the agent development loop ──────────────────────────────────────────


@mcp.tool()
def list_ready_work(owner: str = "", repo: str = "") -> Any:
    """List work items (tasks) that are ready to be claimed — no unmet blockers."""
    o, r = _repo(owner, repo)
    return _request("GET", f"/repos/{o}/{r}/tasks/queue")


@mcp.tool()
def get_issue_context(issue_number: int, owner: str = "", repo: str = "") -> Any:
    """Get the full agent context for an issue: linked spec sections, their acceptance
    criteria, a budgeted/ranked context window, and step-by-step instructions."""
    o, r = _repo(owner, repo)
    return _request("GET", f"/repos/{o}/{r}/agent/context", params={"issue_number": issue_number})


@mcp.tool()
def assemble_context(query: str, budget_tokens: int = 6000, owner: str = "", repo: str = "") -> Any:
    """Retrieve the most relevant, current, trust-ranked context for a free-text task
    query, packed to a token budget. Use when you need background beyond a single issue."""
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/context/assemble",
                    json={"query": query, "budget_tokens": budget_tokens})


@mcp.tool()
def claim_issue(issue_number: int, agent_name: str = "", session_id: str = "",
                owner: str = "", repo: str = "") -> Any:
    """Claim an issue to start work. Passes the claim gate and locks the linked spec
    to you so it can't change underneath you while you implement."""
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/agent/claim-issue",
                    params={"issue_number": issue_number},
                    json={"agent_name": agent_name or None, "session_id": session_id or None})


@mcp.tool()
def update_acceptance_criterion(bead_id: str, ac_id: str, status: str, evidence: str = "",
                                owner: str = "", repo: str = "") -> Any:
    """Record an acceptance criterion's status. status is one of not_met | met | waived.
    Evidence (a PR URL or test/CI link) is required for met and waived — the close gate
    rejects a 'met' AC that has no evidence."""
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/agent/update-ac-status",
                    params={"bead_id": bead_id},
                    json={"ac_id": ac_id, "status": status, "evidence": evidence or None})


# NOTE: the pre_close_check and get_section_locks tools were removed — they wrapped the
# Dolt section-lock endpoints retired in the Postgres consolidation. close_work itself
# enforces the AC/staleness close gate (Postgres), so a separate pre-check is redundant.


@mcp.tool()
def close_work(bead_id: str, reason: str = "", owner: str = "", repo: str = "") -> Any:
    """Close a task. The close gate enforces that every linked acceptance criterion is
    met-with-evidence (or waived); on success the spec's readiness advances to done."""
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/tasks/{bead_id}/close", params={"reason": reason})


@mcp.tool()
def report_blocker(issue_number: int, reason: str, owner: str = "", repo: str = "") -> Any:
    """Report that the spec is inadequate to implement. Reverts each in-flight linked
    spec to needs_rework, unlocks it for the PM, releases your claim, and records the
    reason so it appears in rework diagnostics."""
    o, r = _repo(owner, repo)
    return _request("POST", f"/repos/{o}/{r}/agent/report-blocker",
                    params={"issue_number": issue_number}, json={"reason": reason})


@mcp.tool()
def update_section_status(section_id: str, status: str, linked_pr_url: str = "",
                          owner: str = "", repo: str = "") -> Any:
    """Update a spec section's implementation status (e.g. not_started, in_progress,
    implemented, reviewed), optionally attaching the PR that implements it."""
    o, r = _repo(owner, repo)
    return _request("PATCH", f"/repos/{o}/{r}/agent/sections/{section_id}/status",
                    json={"status": status, "linked_pr_url": linked_pr_url or None})


def main() -> None:
    # Transport + hosted bind config were resolved at construction (see _fastmcp_kwargs).
    mcp.run(transport=_TRANSPORT)


if __name__ == "__main__":
    main()
