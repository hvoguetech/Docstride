"""One-shot connector agent (atlas #506, P3 slice 2) — run an instruction using a workspace's
connectors, in a Freestyle VM.

The agent is handed ONLY the workspace's own AP-project MCP (locked to ``ap_run_action`` + connection
/piece reads) — native tenant isolation (#503) — plus the driver's ``execute_allow`` escape hatch,
without which the read-only spec-writer deny would block every ``ap_*`` tool. No repo is cloned (a
connector task needs no grounding). Gated by ``CONNECTOR_AGENTS_ENABLED``; the SDK runs in the VM via
freestyle-svc. Synchronous (one turn).
"""

from __future__ import annotations

import logging
from typing import Optional

from sqlalchemy.orm import Session

from ..core.config import settings
from ..models.workspace import Workspace
from . import freestyle_client, connector_engine, ai_stage_resolver

logger = logging.getLogger(__name__)

# A misbehaving VM turn shouldn't hang the request forever; env-tunable.
_TURN_TIMEOUT_S = float(getattr(settings, "CONNECTOR_AGENT_TIMEOUT_S", 150))

_SYSTEM_PROMPT = (
    "# Connector agent\n"
    "You carry out tasks by calling this workspace's connected apps through the `connectors` MCP.\n"
    "- First call `ap_list_connections` to see what's connected (each has a pieceName + an "
    "externalId — you pass that externalId to run an action on it).\n"
    "- Discover a piece's actions and their input schema with `ap_research_pieces` and "
    "`ap_get_piece_props` before running.\n"
    "- Run ONE action at a time with `ap_run_action` (pieceName, actionName, input, "
    "connectionExternalId). Do exactly what the user asked — nothing more — and report the result.\n"
    "You can ONLY use these connector tools. You cannot author flows, edit tables, or reach anything "
    "outside this workspace's own connections."
)


def is_enabled() -> bool:
    """On only when the flag is set AND freestyle-svc (where the SDK runs) is reachable."""
    return bool(settings.CONNECTOR_AGENTS_ENABLED) and freestyle_client.is_enabled()


def _reply_text(frames) -> str:
    return "\n".join(f.get("text", "") for f in (frames or [])
                     if isinstance(f, dict) and f.get("type") == "text").strip()


def _tool_calls(frames) -> list[dict]:
    """The connector tool-call trace — the proof the agent actually reached the workspace's apps."""
    return [{"tool": (f.get("tool") or "").split("__")[-1], "allowed": f.get("allowed")}
            for f in (frames or []) if isinstance(f, dict) and f.get("type") == "tool_call"]


def run_connector_turn(db: Session, ws: Workspace, instruction: str, *,
                       model: Optional[str] = None) -> dict:
    """Run ONE connector-agent turn for ``ws``. Returns ``{ok, reply, tool_calls, error}``. Never
    raises for expected conditions (disabled / not configured / no key / freestyle down) — the caller
    maps ``ok=False`` + ``error`` to an HTTP status."""
    if not settings.CONNECTOR_AGENTS_ENABLED:
        return {"ok": False, "error": "connector agents are disabled", "reply": "", "tool_calls": []}
    engine = connector_engine.resolve_connector_engine()
    mcp = engine.agent_tool_surface(db, ws)
    if not mcp:
        return {"ok": False, "error": "connectors are not configured for this workspace",
                "reply": "", "tool_calls": []}
    creds = ai_stage_resolver.effective_creds(db, ws.id, "coding_agent")
    if not creds.api_key:
        return {"ok": False, "error": "no LLM key resolved for this workspace",
                "reply": "", "tool_calls": []}

    # Route the VM's LLM spend through the proxy with this workspace's virtual key when available
    # (atlas #496), so connector-agent spend is metered + budget-enforced like other VM turns. The VM
    # runs off-Railway → the PUBLIC proxy URL. Falls back to the resolved key.
    vm_key, vm_base = creds.api_key, None
    from . import llm_proxy
    if llm_proxy.enabled() and settings.LLM_PROXY_PUBLIC_URL:
        from . import llm_budget
        ws_vkey = llm_budget.workspace_virtual_key(ws)
        if ws_vkey:
            vm_key = ws_vkey
            vm_base = settings.LLM_PROXY_PUBLIC_URL.rstrip("/") + "/anthropic"

    allowed = engine.agent_allowed_tools
    result = freestyle_client.run_agent_turn(
        user_prompt=instruction,
        system_prompt=_SYSTEM_PROMPT,
        anthropic_api_key=vm_key,
        anthropic_base_url=vm_base,
        model=model or creds.model,
        allowed_tools=allowed,
        execute_allow=allowed,   # the read-only hook denies every ap_* tool otherwise
        mcp_servers={"connectors": mcp},
        keep_warm=False,         # one-shot — tear the VM down
        run_id=f"connector-{ws.id}",
        timeout_ms=int(_TURN_TIMEOUT_S * 1000),
        http_timeout=_TURN_TIMEOUT_S + 30.0,
    )
    if result is None:
        return {"ok": False, "error": "freestyle-svc unavailable (FREESTYLE_SERVICE_URL unset)",
                "reply": "", "tool_calls": []}
    return {"ok": bool(result.get("ok")), "reply": _reply_text(result.get("frames")),
            "tool_calls": _tool_calls(result.get("frames")), "error": result.get("error")}
