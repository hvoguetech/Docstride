"""Agent-role catalog + capability resolution.

Read-only composition, mirroring ``agent_registry``: merge the code built-in roles
(``agent_role.BUILTIN_ROLES``) with a workspace's override/custom rows (a row with a built-in's
key overrides it). A role resolves to a set of ros MCP capabilities that an assigned agent
inherits as its effective tool_policy. The ``custom`` role is freeform (an agent on it uses its
own tool_policy), so it carries no inherited capabilities.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from sqlalchemy.orm import Session

from ..models.agent_role import AgentRole, BUILTIN_ROLES, CUSTOM_ROLE_KEY


@dataclass
class ResolvedRole:
    key: str
    label: str
    description: str
    capabilities: list
    is_builtin: bool
    pipeline: bool


def _from_builtin(key: str, b: dict) -> ResolvedRole:
    return ResolvedRole(
        key=key, label=b["label"], description=b.get("description", ""),
        capabilities=list(b.get("capabilities", [])), is_builtin=True,
        pipeline=bool(b.get("pipeline", False)),
    )


def _from_row(row: AgentRole) -> ResolvedRole:
    # A workspace row keeps the 'pipeline' flag from its built-in namesake (if any).
    pipeline = bool(BUILTIN_ROLES.get(row.key, {}).get("pipeline", False))
    return ResolvedRole(
        key=row.key, label=row.label, description=row.description or "",
        capabilities=list(row.capabilities or []), is_builtin=row.is_builtin, pipeline=pipeline,
    )


def list_roles(db: Session, workspace) -> list[ResolvedRole]:
    """The role catalog: built-ins merged with the workspace's rows (row overrides same-key
    built-in; other rows are custom-authored roles)."""
    rows: dict = {}
    if workspace is not None:
        for r in db.query(AgentRole).filter(AgentRole.workspace_id == workspace.id).all():
            rows[r.key] = r
    roles = [
        _from_row(rows[key]) if key in rows else _from_builtin(key, b)
        for key, b in BUILTIN_ROLES.items()
    ]
    roles.extend(_from_row(r) for key, r in rows.items() if key not in BUILTIN_ROLES)
    return roles


def get_role(db: Session, workspace, key: str) -> Optional[ResolvedRole]:
    if workspace is not None:
        row = (
            db.query(AgentRole)
            .filter(AgentRole.workspace_id == workspace.id, AgentRole.key == key)
            .first()
        )
        if row is not None:
            return _from_row(row)
    if key in BUILTIN_ROLES:
        return _from_builtin(key, BUILTIN_ROLES[key])
    return None


def is_governed(role_key: Optional[str]) -> bool:
    """True when a role's capabilities should override the agent's own tool_policy — i.e. a real
    role is assigned and it is not the freeform 'custom' role."""
    return bool(role_key) and role_key != CUSTOM_ROLE_KEY


def capabilities_for(db: Session, workspace, role_key: Optional[str]) -> Optional[list]:
    """The capability list an agent inherits from ``role_key``, or None when the role is unset /
    custom / unknown (caller falls back to the agent's own tool_policy)."""
    if not is_governed(role_key):
        return None
    role = get_role(db, workspace, role_key)
    return list(role.capabilities) if role is not None else None
