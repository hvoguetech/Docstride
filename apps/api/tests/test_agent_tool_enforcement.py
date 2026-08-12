"""Scoped-agent-key ros-tool enforcement (enforcement increment 1).

Exercises the security logic in ``services/agent_authz`` directly — the HTTP ``client`` fixture
overrides ``get_current_user_or_api_key`` (so the auth-choke-point wiring is stubbed in tests), but
the enforcement decision (policy resolution + allow-list + tenant + reads/baseline + warn/enforce)
lives in ``agent_authz.enforce`` and is what matters. A bound agent = a user_type='agent' principal
with ``agent_definition_key`` + ``agent_workspace_id`` set.
"""

import uuid

import pytest
from fastapi import HTTPException

from app.core.config import settings
from app.services import agent_authz, ros_tools

# Route path templates (normalized-equivalent; param names are irrelevant to the map).
R_SECTIONS = "/api/v1/repos/{owner}/{repo}/agent/documents/{doc_id}/sections"   # create_spec_section
R_RELEASES = "/api/v1/repos/{owner}/{repo}/releases"                            # create_release
R_REPO = "/api/v1/repos/{owner}/{repo}"                                         # baseline read
R_WS = "/api/v1/workspaces/{slug}"                                             # unmapped write


def _bind(agent, ws):
    agent.agent_definition_key = "spec_writer"
    agent.agent_workspace_id = ws.id


def _mode(monkeypatch, mode):
    monkeypatch.setattr(settings, "AGENT_TOOL_ENFORCEMENT", mode, raising=False)


def test_policy_resolves_for_bound_agent(db, agent_user, support_ws):
    _bind(agent_user, support_ws)
    db.flush()
    pol = agent_authz.policy_for(db, agent_user)
    assert pol is not None
    assert str(pol.workspace_id) == str(support_ws.id)
    # spec_writer's effective allow-list authors specs but can't cut releases.
    assert "create_spec_section" in pol.allowed_tools
    assert "create_release" not in pol.allowed_tools


def test_human_and_unbound_agent_not_enforced(db, owner, agent_user, monkeypatch):
    _mode(monkeypatch, "enforce")
    # Human → no policy, never enforced (even a write to a random route).
    assert agent_authz.policy_for(db, owner) is None
    agent_authz.enforce(db, owner, "POST", R_RELEASES)
    # Unbound (legacy) agent key → grandfathered.
    assert agent_authz.policy_for(db, agent_user) is None
    agent_authz.enforce(db, agent_user, "POST", R_RELEASES)


def test_allowed_write_passes(db, agent_user, support_ws, monkeypatch):
    _mode(monkeypatch, "enforce")
    _bind(agent_user, support_ws)
    db.flush()
    agent_authz.enforce(db, agent_user, "POST", R_SECTIONS, target_workspace_id=support_ws.id)


def test_disallowed_write_403(db, agent_user, support_ws, monkeypatch):
    _mode(monkeypatch, "enforce")
    _bind(agent_user, support_ws)
    db.flush()
    with pytest.raises(HTTPException) as e:
        agent_authz.enforce(db, agent_user, "POST", R_RELEASES, target_workspace_id=support_ws.id)
    assert e.value.status_code == 403
    assert e.value.detail["tool"] == "create_release"


def test_unmapped_write_confined_403(db, agent_user, support_ws, monkeypatch):
    _mode(monkeypatch, "enforce")
    _bind(agent_user, support_ws)
    db.flush()
    with pytest.raises(HTTPException) as e:
        agent_authz.enforce(db, agent_user, "PATCH", R_WS, target_workspace_id=support_ws.id)
    assert e.value.status_code == 403  # bound agents are confined to allow-listed tools


def test_reads_not_enforced(db, agent_user, support_ws, monkeypatch):
    _mode(monkeypatch, "enforce")
    _bind(agent_user, support_ws)
    db.flush()
    # A GET the agent has no explicit tool for is still allowed (reads are a fast-follow).
    agent_authz.enforce(db, agent_user, "GET", R_RELEASES, target_workspace_id=support_ws.id)


def test_baseline_write_allowed(db, agent_user, support_ws, monkeypatch):
    _mode(monkeypatch, "enforce")
    _bind(agent_user, support_ws)
    db.flush()
    agent_authz.enforce(db, agent_user, "GET", R_REPO, target_workspace_id=support_ws.id)


def test_cross_tenant_403(db, agent_user, support_ws, monkeypatch):
    _mode(monkeypatch, "enforce")
    _bind(agent_user, support_ws)
    db.flush()
    with pytest.raises(HTTPException) as e:
        agent_authz.enforce(db, agent_user, "POST", R_SECTIONS, target_workspace_id=uuid.uuid4())
    assert e.value.status_code == 403


def test_warn_mode_allows_but_logs(db, agent_user, support_ws, monkeypatch, caplog):
    _mode(monkeypatch, "warn")
    _bind(agent_user, support_ws)
    db.flush()
    with caplog.at_level("WARNING"):
        agent_authz.enforce(db, agent_user, "POST", R_RELEASES, target_workspace_id=support_ws.id)
    assert "would_block" in caplog.text


def test_off_mode_no_op(db, agent_user, support_ws, monkeypatch):
    _mode(monkeypatch, "off")
    _bind(agent_user, support_ws)
    db.flush()
    agent_authz.enforce(db, agent_user, "POST", R_RELEASES, target_workspace_id=support_ws.id)


def test_map_integrity_covers_builtin_capabilities():
    from app.models.agent_role import BUILTIN_ROLES

    mapped = set(ros_tools.TOOL_ROUTES.values()) | set(ros_tools.READ_TOOLS)
    caps = {c for r in BUILTIN_ROLES.values() for c in r.get("capabilities", [])}
    missing = caps - mapped
    assert not missing, f"BUILTIN_ROLES capabilities not covered by TOOL_ROUTES/READ_TOOLS: {missing}"
