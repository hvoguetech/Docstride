"""Scoped-agent-key ros-tool enforcement (increment 1).

See docs/agent-tool-enforcement-increment-1.md. A BOUND agent = a ``user_type='agent'`` principal
whose key carries ``agent_definition_key`` + ``agent_workspace_id``. For such a caller a WRITE must
map to a ros tool in its effective allow-list and target its own workspace, else 403 (mode
``enforce``) or a shadow-logged warning (mode ``warn``). Humans and legacy/unbound agent keys are
never affected. Fail-open on internal errors so an enforcement bug can never take auth down.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from ..core.config import settings
from . import ros_tools

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AgentPolicy:
    workspace_id: uuid.UUID
    allowed_tools: frozenset
    repository_id: Optional[uuid.UUID] = None   # when set, confined to this one repo in the workspace


def is_bound_agent(user) -> bool:
    """True iff this principal is an agent key SCOPED to a definition + workspace."""
    return bool(
        getattr(user, "user_type", None) == "agent"
        and getattr(user, "agent_definition_key", None)
        and getattr(user, "agent_workspace_id", None)
    )


def policy_for(db: Session, user) -> Optional[AgentPolicy]:
    """The scoped policy for a bound agent, else None (human / unbound → not enforced)."""
    if not is_bound_agent(user):
        return None
    from ..models.workspace import Workspace
    from . import agent_registry

    repo_id = getattr(user, "agent_repository_id", None)
    ws = db.query(Workspace).filter(Workspace.id == user.agent_workspace_id).first()
    if ws is None:
        return AgentPolicy(user.agent_workspace_id, frozenset(), repository_id=repo_id)
    try:
        cfg = agent_registry.get_effective_config(db, ws, None, user.agent_definition_key)
        tools = frozenset(cfg.tool_policy) if cfg else frozenset()
    except Exception:  # pragma: no cover - resolution is best-effort
        logger.exception("agent policy resolve failed for user=%s", getattr(user, "id", "?"))
        tools = frozenset()
    return AgentPolicy(ws.id, tools, repository_id=repo_id)


def enforce(db: Session, user, method: str, route_path: str, *,
            target_workspace_id=None, target_repository_id=None) -> None:
    """Enforce (or shadow-warn) a bound agent's request. No-op for humans / unbound / mode='off'."""
    mode = (settings.AGENT_TOOL_ENFORCEMENT or "warn").lower()
    if mode == "off":
        return
    try:
        pol = policy_for(db, user)
    except Exception:  # pragma: no cover - never break auth on an enforcement bug
        logger.exception("agent enforcement: policy_for failed")
        if (method or "GET").upper() in ros_tools.WRITE_METHODS:   # writes fail closed (M3.3)
            raise HTTPException(status_code=503, detail="Agent permission check unavailable — retry shortly")
        return
    if pol is None:
        return  # human or unbound/legacy agent key — grandfathered

    method = (method or "GET").upper()

    # 1) Tenant scope — a bound agent may only act within its own workspace.
    if target_workspace_id is not None and str(target_workspace_id) != str(pol.workspace_id):
        return _decide(mode, user, "cross-tenant", route_path,
                       f"target workspace {target_workspace_id} != agent workspace {pol.workspace_id}")

    # 1b) Repo scope — a repo-confined key may only touch its one repo (when the target resolves to a
    #     repo; workspace-level endpoints with no repo in the path are unaffected).
    if (pol.repository_id is not None and target_repository_id is not None
            and str(target_repository_id) != str(pol.repository_id)):
        return _decide(mode, user, "cross-repo", route_path,
                       f"target repo {target_repository_id} != agent repo {pol.repository_id}")

    # 2) Baseline plumbing is always allowed.
    norm = ros_tools.normalize(route_path or "")
    if (method, norm) in ros_tools.BASELINE:
        return

    # 3) A governed ros tool (read OR write) must be in the agent's allow-list. Classified by tool,
    #    not method — several read tools are POST (assemble_context / query_project_data).
    tool = ros_tools.resolve_tool(method, route_path)
    if tool is not None:
        if tool not in pol.allowed_tools:
            return _decide(mode, user, tool, route_path, "tool not in agent allow-list")
        return  # allowed governed tool

    # 4) Not a governed tool: confine WRITES (bound agents may only write via allow-listed tools),
    #    but let unmapped READs through (a tool's internal resolution GETs) — tenant scope applied above.
    if method in ros_tools.WRITE_METHODS:
        return _decide(mode, user, None, route_path, "write route not mapped to any ros tool")
    # unmapped read → allow


def _decide(mode: str, user, tool: Optional[str], route_path: str, reason: str) -> None:
    """403 in enforce mode; log+allow (shadow) in warn mode."""
    if mode == "enforce":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": "tool_not_allowed", "tool": tool, "allowed": False, "reason": reason},
        )
    logger.warning(
        "agent-tool-enforcement[warn] would_block agent=%s tool=%s route=%s reason=%s",
        getattr(user, "username", getattr(user, "id", "?")), tool or "<unmapped>", route_path, reason,
    )
