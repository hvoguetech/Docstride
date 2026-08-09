"""Activepieces CE client (atlas #505, P2) — drives the connector engine's connections API.

CE has no platform API key (that's EE), so we authenticate as a normal ADMIN service-account user
(``ACTIVEPIECES_SVC_EMAIL``/``PASSWORD``): sign in → session JWT → call ``/api/v1/app-connections``
with that bearer, exactly like the AP frontend does. The token is cached process-wide and refreshed
on expiry / 401.

Tenant isolation is AP-NATIVE: each workspace maps 1:1 to its own AP project (created on demand via
``create_project``; see the ``activepieces_projects`` mapping table + #503 revised design), so every
connection call is scoped to that project's id. The ``connector_connection`` mapping table still
records per-connection metadata, and we stamp a workspace-namespaced ``externalId`` for traceability.

Only ``SECRET_TEXT`` (API-key/token) connections are created here for now; OAuth2 connectors need
per-provider OAuth app credentials configured in AP first (a follow-up).
"""

from __future__ import annotations

import json
import threading
import time
from typing import Optional

import httpx

from ..core.config import settings


class ActivepiecesError(Exception):
    """A connector-engine call failed. ``detail`` is safe to surface to the caller."""

    def __init__(self, detail: str, status_code: int = 502):
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


_TOKEN_LOCK = threading.Lock()
_token: Optional[str] = None
_token_exp: float = 0.0


def is_configured() -> bool:
    # Project-per-workspace: we create AP projects on demand, so a global project id is NOT
    # required — only the instance URL + service-account creds.
    return bool(settings.ACTIVEPIECES_URL and settings.ACTIVEPIECES_SVC_EMAIL
               and settings.ACTIVEPIECES_SVC_PASSWORD)


def _base() -> str:
    return (settings.ACTIVEPIECES_URL or "").rstrip("/")


def _sign_in() -> str:
    """Fresh session token for the service account."""
    try:
        r = httpx.post(
            f"{_base()}/api/v1/authentication/sign-in",
            json={"email": settings.ACTIVEPIECES_SVC_EMAIL, "password": settings.ACTIVEPIECES_SVC_PASSWORD},
            timeout=20,
        )
        r.raise_for_status()
        tok = r.json().get("token")
        if not tok:
            raise ActivepiecesError("connector engine sign-in returned no token")
        return tok
    except httpx.HTTPError as e:
        raise ActivepiecesError(f"connector engine sign-in failed: {e}") from e


def _get_token(force: bool = False) -> str:
    global _token, _token_exp
    with _TOKEN_LOCK:
        if force or not _token or time.time() >= _token_exp:
            _token = _sign_in()
            # AP tokens last ~7 days; refresh well before. Re-auth is cheap.
            _token_exp = time.time() + 6 * 60 * 60
        return _token


def _request(method: str, path: str, *, params: dict | None = None, json: dict | None = None) -> httpx.Response:
    """Authenticated request with a one-shot re-auth on 401."""
    url = f"{_base()}{path}"
    for attempt in (1, 2):
        token = _get_token(force=(attempt == 2))
        try:
            r = httpx.request(method, url, params=params, json=json,
                              headers={"Authorization": f"Bearer {token}"}, timeout=25)
        except httpx.HTTPError as e:
            raise ActivepiecesError(f"connector engine unreachable: {e}") from e
        if r.status_code == 401 and attempt == 1:
            continue  # token expired/invalid — refresh and retry once
        return r
    return r  # pragma: no cover


def create_project(*, display_name: str, external_id: str) -> str:
    """Create a fresh AP project (our per-workspace tenant boundary) and return its id.

    ``external_id`` is the workspace id — AP enforces its uniqueness, so a duplicate create is a
    conflict we surface. CE exposes multi-project via the API even though the management UI is EE."""
    body = {"displayName": display_name, "externalId": external_id}
    r = _request("POST", "/api/v1/projects", json=body)
    if r.status_code >= 400:
        detail = "could not create connector project"
        try:
            j = r.json()
            detail = j.get("message") or j.get("error") or detail
        except Exception:
            pass
        raise ActivepiecesError(f"{detail}", status_code=400 if r.status_code < 500 else 502)
    pid = (r.json() or {}).get("id")
    if not pid:
        raise ActivepiecesError("connector project create returned no id")
    return pid


def find_project_by_external_id(external_id: str) -> Optional[str]:
    """Return the AP project id whose externalId matches, or None. Lets us recover the mapping if our
    row was lost but AP already has the project (externalId = workspace id is our idempotency key)."""
    r = _request("GET", "/api/v1/projects", params={"externalId": external_id, "limit": 1})
    if r.status_code >= 400:
        return None
    for p in (r.json() or {}).get("data") or []:
        if p.get("externalId") == external_id:
            return p.get("id")
    return None


def list_connections(project_id: str) -> list[dict]:
    """All connections in the workspace's AP project. Callers reconcile against the mapping table."""
    r = _request("GET", "/api/v1/app-connections", params={"projectId": project_id, "limit": 100})
    if r.status_code >= 400:
        raise ActivepiecesError(f"list connections failed ({r.status_code})")
    return (r.json() or {}).get("data") or []


# Auth types whose credentials are plain form fields we can capture + pass through directly (no
# OAuth redirect / per-provider app). AP validates + encrypts them; we only store a reference.
FORM_AUTH_TYPES = ("SECRET_TEXT", "CUSTOM_AUTH", "BASIC_AUTH")


def auth_schema(auth) -> tuple[Optional[str], list[dict]]:
    """``(auth_type, fields)`` for a piece's connect form, derived from its AP ``auth`` block.

    ``fields`` is ``[{name, label, type, required, secret}]``. For OAUTH2 (self-hosted CE has no
    platform OAuth app) the fields are the per-connection ``client_id`` / ``client_secret`` the owner
    supplies before the consent redirect. ``auth`` may be a dict or a list of options (some pieces,
    e.g. Slack/Google, expose a list) — we take the first typed option."""
    if isinstance(auth, list):
        auth = next((a for a in auth if isinstance(a, dict) and a.get("type")), None)
    if not isinstance(auth, dict):
        return None, []
    atype = auth.get("type")
    if atype == "OAUTH2":
        return atype, [
            {"name": "client_id", "label": "Client ID", "type": "SHORT_TEXT",
             "required": True, "secret": False},
            {"name": "client_secret", "label": "Client secret", "type": "SECRET_TEXT",
             "required": True, "secret": True},
        ]
    if atype == "SECRET_TEXT":
        return atype, [{"name": "secret_text", "label": auth.get("displayName") or "API key / token",
                        "type": "SECRET_TEXT", "required": True, "secret": True}]
    if atype == "BASIC_AUTH":
        props = auth.get("props") if isinstance(auth.get("props"), dict) else {}

        def _label(k: str, default: str) -> str:
            p = props.get(k) if isinstance(props.get(k), dict) else {}
            return (p or {}).get("displayName") or default

        return atype, [
            {"name": "username", "label": _label("username", "Username"),
             "type": "SHORT_TEXT", "required": True, "secret": False},
            {"name": "password", "label": _label("password", "Password"),
             "type": "SECRET_TEXT", "required": True, "secret": True},
        ]
    if atype == "CUSTOM_AUTH":
        fields: list[dict] = []
        for pn, p in (auth.get("props") or {}).items():
            if not isinstance(p, dict):
                continue
            ptype = p.get("type") or "SHORT_TEXT"
            fields.append({"name": pn, "label": p.get("displayName") or pn, "type": ptype,
                           "required": bool(p.get("required", True)), "secret": ptype == "SECRET_TEXT"})
        return atype, fields
    return atype, []  # OAUTH2 / unknown → no direct form


def _build_connection_value(auth_type: str, fields: dict) -> dict:
    """The AP ``value`` payload for a connection of ``auth_type`` from flat form ``fields``."""
    if auth_type == "SECRET_TEXT":
        return {"type": "SECRET_TEXT", "secret_text": fields.get("secret_text") or fields.get("secret") or ""}
    if auth_type == "BASIC_AUTH":
        return {"type": "BASIC_AUTH", "username": fields.get("username") or "",
                "password": fields.get("password") or ""}
    if auth_type == "CUSTOM_AUTH":
        return {"type": "CUSTOM_AUTH", "props": dict(fields)}
    raise ActivepiecesError(f"unsupported connection auth type: {auth_type}", status_code=400)


def create_app_connection(*, project_id: str, piece_name: str, display_name: str, external_id: str,
                          auth_type: str, fields: dict) -> dict:
    """Create a form-based connection (``SECRET_TEXT`` / ``CUSTOM_AUTH`` / ``BASIC_AUTH``) in the
    workspace's AP project. ``fields`` are the raw form values keyed by field name (e.g. Jira Cloud:
    ``instanceUrl`` / ``email`` / ``apiToken``). AP validates + encrypts the credentials; ``external_id``
    is our workspace-namespaced tenant tag. Returns the created connection (incl. its ``id``)."""
    return _post_app_connection({
        "displayName": display_name,
        "pieceName": piece_name,
        "projectId": project_id,
        "externalId": external_id,
        "type": auth_type,
        "value": _build_connection_value(auth_type, fields),
    })


def _post_app_connection(body: dict) -> dict:
    """POST an app-connection to AP; surface AP's validation message (bad key/URL, OAuth exchange
    failure) without leaking internals."""
    r = _request("POST", "/api/v1/app-connections", json=body)
    if r.status_code >= 400:
        detail = "could not create connection"
        try:
            j = r.json()
            detail = j.get("message") or j.get("error") or detail
        except Exception:
            pass
        raise ActivepiecesError(f"{detail}", status_code=400 if r.status_code < 500 else 502)
    return r.json()


def create_secret_text_connection(*, project_id: str, piece_name: str, display_name: str,
                                   external_id: str, secret: str) -> dict:
    """Back-compat wrapper — a single-secret (``SECRET_TEXT``) connection. See ``create_app_connection``."""
    return create_app_connection(project_id=project_id, piece_name=piece_name, display_name=display_name,
                                 external_id=external_id, auth_type="SECRET_TEXT",
                                 fields={"secret_text": secret})


def create_oauth2_connection(*, project_id: str, piece_name: str, display_name: str, external_id: str,
                             client_id: str, client_secret: str, code: str, redirect_url: str,
                             scope: str, authorization_method: Optional[str] = None,
                             code_verifier: Optional[str] = None, props: Optional[dict] = None) -> dict:
    """Create an OAUTH2 connection. AP exchanges the authorization ``code`` at the piece's token URL
    using ``client_id``/``client_secret`` + ``redirect_url`` and stores the resulting tokens — we
    only keep a reference, never the tokens. ``code_verifier`` is sent for PKCE providers (Google
    web OAuth uses none). ``scope`` is space-separated."""
    value: dict = {
        "type": "OAUTH2",
        "client_id": client_id,
        "client_secret": client_secret,
        "code": code,
        "redirect_url": redirect_url,
        "scope": scope,
    }
    if authorization_method:
        value["authorization_method"] = authorization_method
    if code_verifier:
        value["code_challenge"] = code_verifier
    if props:
        value["props"] = props
    return _post_app_connection({
        "displayName": display_name,
        "pieceName": piece_name,
        "projectId": project_id,
        "externalId": external_id,
        "type": "OAUTH2",
        "value": value,
    })


def piece_oauth2_meta(piece_name: str) -> Optional[dict]:
    """The OAuth2 authorize URL / scope / PKCE flag for a piece, from AP's public metadata — used to
    build the consent redirect. Returns ``None`` when the piece isn't OAuth2. The piece ``auth`` may
    be a dict or a list of auth options; we take the first OAUTH2 one."""
    base = _base()
    if not base or not piece_name:
        return None
    try:
        r = httpx.get(f"{base}/api/v1/pieces/{piece_name}", timeout=20)
        r.raise_for_status()
        piece = r.json()
    except httpx.HTTPError:
        return None
    auth = piece.get("auth") if isinstance(piece, dict) else None
    options = auth if isinstance(auth, list) else [auth]
    for a in options:
        if isinstance(a, dict) and a.get("type") == "OAUTH2":
            scope = a.get("scope")
            return {
                "auth_url": a.get("authUrl"),
                "scope": " ".join(scope) if isinstance(scope, list) else (scope or ""),
                "pkce": bool(a.get("pkce")),
                "authorization_method": a.get("authorizationMethod"),
            }
    return None


def delete_connection(connection_id: str) -> None:
    r = _request("DELETE", f"/api/v1/app-connections/{connection_id}")
    # 404 is fine (already gone) — treat as success so our mapping row can be cleaned up.
    if r.status_code >= 400 and r.status_code != 404:
        raise ActivepiecesError(f"delete connection failed ({r.status_code})")


# ── per-project MCP (atlas #506, P3) — the runtime path agents use to reach connectors ──
#
# Each workspace's AP project exposes an MCP server. AP ships ~41 tools (flow authoring, tables,
# run-management, discovery) and disables ap_run_action + ap_delete_flow BY DEFAULT. We lock each
# project's surface to the SAFE set below: the only mutating capability an agent gets is
# ``ap_run_action`` (run one connector action with a workspace connection); everything that authors
# flows / mutates tables / deletes / bulk-runs is disabled. AP keeps read-only tools visible
# regardless of ``disabledTools`` (harmless). Pinned to the AP image we deploy (0.86.3) — revisit the
# tool list on an AP upgrade. The agent-facing allow-list (``mcp__connectors__*``) is enforced
# separately in the agent runtime; ``disabledTools`` is defense-in-depth + it ENABLES ap_run_action.
AGENT_SAFE_TOOLS = [
    "ap_run_action", "ap_list_connections", "ap_research_pieces", "ap_get_piece_props",
    "ap_resolve_property_options", "ap_resolve_property_chain", "ap_validate_step_config",
]
_ALL_MCP_TOOLS = [
    "ap_add_branch", "ap_add_step", "ap_build_flow", "ap_change_flow_status", "ap_create_flow",
    "ap_create_table", "ap_delete_branch", "ap_delete_records", "ap_delete_step", "ap_delete_table",
    "ap_delete_flow", "ap_duplicate_flow", "ap_find_records", "ap_flow_structure", "ap_get_piece_props",
    "ap_get_run", "ap_insert_records", "ap_list_ai_models", "ap_list_connections", "ap_list_flows",
    "ap_list_runs", "ap_list_tables", "ap_lock_and_publish", "ap_manage_fields", "ap_manage_notes",
    "ap_read_step_code", "ap_rename_flow", "ap_research_pieces", "ap_resolve_property_chain",
    "ap_resolve_property_options", "ap_retry_run", "ap_run_action", "ap_setup_guide", "ap_test_flow",
    "ap_test_step", "ap_update_branch", "ap_update_record", "ap_update_step", "ap_update_trigger",
    "ap_validate_flow", "ap_validate_step_config",
]
_AGENT_DISABLED_TOOLS = sorted(t for t in _ALL_MCP_TOOLS if t not in set(AGENT_SAFE_TOOLS))


def provision_project_mcp(project_id: str) -> None:
    """Lock a project's MCP tool surface to the safe agent set (disable every mutating tool except
    ap_run_action; this call also ENABLES ap_run_action, which AP disables by default). Idempotent."""
    r = _request("POST", f"/api/v1/projects/{project_id}/mcp-server",
                 json={"disabledTools": _AGENT_DISABLED_TOOLS})
    if r.status_code >= 400:
        raise ActivepiecesError(f"could not lock down project MCP ({r.status_code})")


def mint_project_mcp_token(project_id: str) -> tuple[str, str]:
    """Mint a short-lived MCP access token for a project. Returns ``(mcp_url, token)``. The agent
    runtime injects these as an http MCP server so the agent can list connections + run actions in
    THIS workspace's project ONLY (AP-native tenant isolation, atlas #503/#506)."""
    r = _request("POST", f"/api/v1/projects/{project_id}/mcp-server/token")
    if r.status_code >= 400:
        raise ActivepiecesError(f"could not mint project MCP token ({r.status_code})")
    j = r.json() or {}
    url, token = j.get("mcpServerUrl"), j.get("mcpToken")
    if not url or not token:
        raise ActivepiecesError("project MCP token response missing url/token")
    return url, token


# ── deterministic action run (atlas #506 scaling C) — no LLM, no VM ──
#
# The connector-agent path runs an LLM in a Freestyle VM. For deterministic "run action Y with inputs
# Z" (automation, or a manual one-off), skip both: call the project MCP's ``ap_run_action`` tool
# directly over ``POST /mcp`` (JSON-RPC), scoped to the workspace's own project (native isolation) and
# the locked-down tool surface. AP still executes the action via its engine (an adhoc flow it polls to
# completion, so this blocks up to ~120s) — a future optimization is a persistent sync-webhook flow,
# but this removes the LLM+VM entirely, which is the expensive part.

def _parse_mcp_rpc(resp: httpx.Response) -> dict:
    """MCP streamable-HTTP replies as application/json OR text/event-stream (SSE). Return the last
    JSON-RPC payload."""
    if "text/event-stream" in resp.headers.get("content-type", ""):
        last: dict = {}
        for line in resp.text.splitlines():
            if line.startswith("data:"):
                try:
                    last = json.loads(line[5:].strip())
                except Exception:
                    pass
        return last
    try:
        return resp.json()
    except Exception:
        return {}


def _mcp_tools_call(url: str, token: str, name: str, arguments: dict, *, timeout: float) -> dict:
    """Initialize an MCP session on the project's ``/mcp`` endpoint and invoke one tool. Returns the
    tool result ``{ok, output, error}`` (``output`` = the tool's text content)."""
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
               "Authorization": f"Bearer {token}"}
    try:
        ri = httpx.post(url, headers=headers, timeout=30, json={
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                       "clientInfo": {"name": "atlas", "version": "0"}}})
        if ri.status_code >= 400:
            raise ActivepiecesError(f"connector MCP init failed ({ri.status_code})")
        sid = ri.headers.get("mcp-session-id") or ri.headers.get("Mcp-Session-Id")
        if sid:
            headers["Mcp-Session-Id"] = sid
            httpx.post(url, headers=headers, timeout=20,
                       json={"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})
        r = httpx.post(url, headers=headers, timeout=timeout, json={
            "jsonrpc": "2.0", "id": 2, "method": "tools/call",
            "params": {"name": name, "arguments": arguments}})
    except httpx.HTTPError as e:
        raise ActivepiecesError(f"connector engine unreachable: {e}") from e
    payload = _parse_mcp_rpc(r)
    if payload.get("error"):
        raise ActivepiecesError((payload["error"] or {}).get("message") or "connector action failed",
                                status_code=400)
    res = payload.get("result") or {}
    texts = [c.get("text", "") for c in (res.get("content") or [])
             if isinstance(c, dict) and c.get("type") == "text"]
    output = "\n".join(t for t in texts if t).strip()
    is_error = bool(res.get("isError"))
    # ``structuredContent`` (MCP 2025) is the action's structured result when the server provides it.
    return {"ok": not is_error, "output": output,
            "data": res.get("structuredContent"), "error": output if is_error else None}


def _action_result_json(output: str):
    """AP formats ap_run_action as ``✅ <Action> completed (run <id>).\\n\\n<result>``. The result
    after the blank line is the action's own output — parse it as JSON when it is one (for data-flow)."""
    s = output or ""
    idx = s.find("\n\n")
    tail = (s[idx + 2:] if idx != -1 else s).strip()
    if not tail or tail[0] not in "{[":
        return None
    try:
        return json.loads(tail)
    except Exception:
        return None


def run_action(project_id: str, *, piece_name: str, action_name: str,
               input: Optional[dict] = None, connection_external_id: Optional[str] = None,
               timeout: float = 130.0) -> dict:
    """Run ONE connector action synchronously via the project's MCP ``ap_run_action`` — no LLM, no VM.
    Returns ``{ok, output, error}``. Blocks up to ~120s (AP polls the run internally)."""
    url, token = mint_project_mcp_token(project_id)
    args: dict = {"pieceName": piece_name, "actionName": action_name, "input": input or {}}
    if connection_external_id:
        args["connectionExternalId"] = connection_external_id
    res = _mcp_tools_call(url, token, "ap_run_action", args, timeout=timeout)
    # AP reports action failures (missing inputs, bad key, engine error) as ``❌``-prefixed TEXT even
    # when the MCP call itself succeeded (isError stays false), and success as ``✅``. Normalize to a
    # reliable ok flag so callers don't parse prose.
    out = res.get("output") or ""
    if res.get("ok") and out.startswith("❌"):
        return {"ok": False, "output": out, "data": None, "error": out}
    # Structured result for pipeline data-flow: server-provided structuredContent, else parse the text.
    if res.get("data") is None:
        res["data"] = _action_result_json(out)
    return res


def list_pieces() -> list[dict]:
    """The engine's PUBLIC piece catalog (raw list). Callers shape + apply the allow-list. Returns
    ``[]`` when no instance URL is set; raises ``httpx.HTTPError`` when the instance is unreachable."""
    base = _base()
    if not base:
        return []
    r = httpx.get(f"{base}/api/v1/pieces", timeout=15)
    r.raise_for_status()
    j = r.json()
    return j if isinstance(j, list) else []


def get_piece_actions(piece_name: str) -> list[dict]:
    """A piece's actions + input schema, from AP's PUBLIC per-piece metadata
    (``GET /api/v1/pieces/{pieceName}``) — powers the pipeline connector-node config panel (atlas
    #534). Returns ``[{name, displayName, description, props:[{name, displayName, type, required}]}]``,
    sorted by display name. No auth (the piece catalog is public)."""
    base = _base()
    if not base or not piece_name:
        return []
    try:
        r = httpx.get(f"{base}/api/v1/pieces/{piece_name}", timeout=20)
        r.raise_for_status()
        piece = r.json()
    except httpx.HTTPError as e:
        raise ActivepiecesError(f"could not load connector actions: {e}") from e
    actions = piece.get("actions") if isinstance(piece, dict) else None
    out: list[dict] = []
    for name, a in (actions or {}).items():
        if not isinstance(a, dict):
            continue
        props = [
            {"name": pn, "displayName": p.get("displayName") or pn,
             "type": p.get("type"), "required": bool(p.get("required"))}
            for pn, p in (a.get("props") or {}).items() if isinstance(p, dict)
        ]
        out.append({"name": a.get("name") or name, "displayName": a.get("displayName") or name,
                    "description": a.get("description") or "", "props": props})
    out.sort(key=lambda x: (x["displayName"] or "").lower())
    return out
