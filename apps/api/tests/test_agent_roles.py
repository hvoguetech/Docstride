"""Agent-role catalog + capability governance (Agents control plane follow-on).

A governed role (assigned, non-'custom') supplies the effective tool_policy the agent inherits;
'custom' or no role falls back to the agent's own tool_policy. Built-in roles resolve from code.
"""

from app.models.agent_definition import AgentDefinition
from app.services import agent_registry, agent_role_registry


def test_builtin_roles_listed():
    # Workspace=None → just the code built-ins, no DB row needed.
    keys = {r.key for r in agent_role_registry.list_roles(None, None)}
    assert {"spec_writer", "reviewer", "architecture_planner", "test_case_planner",
            "developer", "program_manager", "custom"} <= keys


def test_capabilities_for_governed_vs_freeform():
    dev = agent_role_registry.capabilities_for(None, None, "developer")
    assert dev and "mark_dev_done" in dev
    # A developer role must NOT be able to close — closing isn't a capability at all.
    assert "close_work" not in dev and "update_issue" not in dev
    # 'custom' and unset are freeform → None (caller uses the agent's own tool_policy).
    assert agent_role_registry.capabilities_for(None, None, "custom") is None
    assert agent_role_registry.capabilities_for(None, None, None) is None


def _mk(db, ws, owner, *, role_key, tool_policy):
    row = AgentDefinition(
        workspace_id=ws.id, key=f"a_{role_key or 'none'}", display_name="A",
        node_type="custom", role_key=role_key, tool_policy=tool_policy,
        enabled=True, runtime="spec_agent", is_builtin=False, created_by_id=owner.id,
    )
    db.add(row)
    db.flush()
    return row


def test_role_governs_effective_tool_policy(db, support_ws, owner):
    _mk(db, support_ws, owner, role_key="program_manager", tool_policy=["SHOULD_BE_IGNORED"])
    eff = agent_registry.get_effective_config(db, support_ws, None, "a_program_manager")
    assert "create_release" in eff.tool_policy          # from the PM role
    assert "SHOULD_BE_IGNORED" not in eff.tool_policy    # own tool_policy is overridden by the role


def test_custom_role_uses_own_tool_policy(db, support_ws, owner):
    _mk(db, support_ws, owner, role_key="custom", tool_policy=["my_special_tool"])
    eff = agent_registry.get_effective_config(db, support_ws, None, "a_custom")
    assert eff.tool_policy == ["my_special_tool"]


def test_no_role_uses_own_tool_policy(db, support_ws, owner):
    _mk(db, support_ws, owner, role_key=None, tool_policy=["own_tool"])
    eff = agent_registry.get_effective_config(db, support_ws, None, "a_none")
    assert eff.tool_policy == ["own_tool"]
