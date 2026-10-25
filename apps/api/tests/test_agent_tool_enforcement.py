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
R_SECTIONS = "/api/v1/repos/{owner}/{repo}/agent/documents/{doc_id}/sections"   # create_spec_section (write)
R_RELEASES = "/api/v1/repos/{owner}/{repo}/releases"                            # create_release (write); GET is unmapped
R_REPO = "/api/v1/repos/{owner}/{repo}"                                         # baseline
R_WS = "/api/v1/workspaces/{slug}"                                             # unmapped write
R_GET_DOC = "/api/v1/repos/{owner}/{repo}/documents/{doc_id}"                   # get_document (read, in spec_writer)
R_GET_ISSUE = "/api/v1/repos/{owner}/{repo}/issues/{n}"                         # get_issue (read, NOT in spec_writer)
R_KB_ASK = "/api/v1/repos/{owner}/{repo}/kb/ask"                               # query_project_data (POST-read)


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


def test_mapped_read_in_allowlist_passes(db, agent_user, support_ws, monkeypatch):
    _mode(monkeypatch, "enforce")
    _bind(agent_user, support_ws)
    db.flush()
    # get_document is in spec_writer's allow-list.
    agent_authz.enforce(db, agent_user, "GET", R_GET_DOC, target_workspace_id=support_ws.id)


def test_mapped_read_not_in_allowlist_403(db, agent_user, support_ws, monkeypatch):
    _mode(monkeypatch, "enforce")
    _bind(agent_user, support_ws)
    db.flush()
    with pytest.raises(HTTPException) as e:
        agent_authz.enforce(db, agent_user, "GET", R_GET_ISSUE, target_workspace_id=support_ws.id)
    assert e.value.status_code == 403 and e.value.detail["tool"] == "get_issue"


def test_post_read_classified_not_confined(db, agent_user, support_ws, monkeypatch):
    _mode(monkeypatch, "enforce")
    _bind(agent_user, support_ws)
    db.flush()
    # query_project_data is a POST *read* — it must be recognized as its tool, not mistaken for an
    # unmapped write. spec_writer lacks it → denied by NAME (proving classification).
    with pytest.raises(HTTPException) as e:
        agent_authz.enforce(db, agent_user, "POST", R_KB_ASK, target_workspace_id=support_ws.id)
    assert e.value.status_code == 403 and e.value.detail["tool"] == "query_project_data"


def test_unmapped_read_passes(db, agent_user, support_ws, monkeypatch):
    _mode(monkeypatch, "enforce")
    _bind(agent_user, support_ws)
    db.flush()
    # An unmapped GET (e.g. a tool's internal resolution call) passes — tenant scope still applied.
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


def _mint(slug, key):
    return f"/api/v1/workspaces/{slug}/agents/{key}/mint-key"


def test_repo_scoped_key_confined_to_its_repo(db, agent_user, support_ws, repo, monkeypatch):
    _mode(monkeypatch, "enforce")
    repo.workspace_id = support_ws.id           # the agent's one allowed repo (real FK)
    agent_user.agent_definition_key = "spec_writer"
    agent_user.agent_workspace_id = support_ws.id
    agent_user.agent_repository_id = repo.id
    db.flush()
    # allowed on its own repo
    agent_authz.enforce(db, agent_user, "POST", R_SECTIONS,
                        target_workspace_id=support_ws.id, target_repository_id=repo.id)
    # denied on a DIFFERENT repo (even in the same workspace)
    with pytest.raises(HTTPException) as e:
        agent_authz.enforce(db, agent_user, "POST", R_SECTIONS,
                            target_workspace_id=support_ws.id, target_repository_id=uuid.uuid4())
    assert e.value.status_code == 403 and e.value.detail["tool"] == "cross-repo"


def test_workspace_wide_key_touches_any_repo(db, agent_user, support_ws, monkeypatch):
    _mode(monkeypatch, "enforce")
    agent_user.agent_definition_key = "spec_writer"
    agent_user.agent_workspace_id = support_ws.id
    agent_user.agent_repository_id = None   # not repo-confined
    db.flush()
    # any repo in the workspace passes the repo check (it's skipped when the key isn't repo-scoped)
    agent_authz.enforce(db, agent_user, "POST", R_SECTIONS,
                        target_workspace_id=support_ws.id, target_repository_id=uuid.uuid4())


def test_mint_repo_scoped_key(client, support_ws, owner, repo, db):
    repo.workspace_id = support_ws.id
    db.flush()
    resp = client.post(_mint(support_ws.slug, "spec_writer"),
                       json={"repository": f"{owner.username}/{repo.name}"})
    assert resp.status_code == 201, resp.text
    assert resp.json()["repository"] == f"{owner.username}/{repo.name}"
    from app.models.user import User
    agent = db.query(User).filter(User.username == resp.json()["username"]).first()
    assert str(agent.agent_repository_id) == str(repo.id)


def test_mint_repo_not_in_workspace_404(client, support_ws, owner):
    resp = client.post(_mint(support_ws.slug, "spec_writer"),
                       json={"repository": f"{owner.username}/nope-repo"})
    assert resp.status_code == 404


def test_mint_scoped_key_binds_agent(client, support_ws, db):
    r = client.post(_mint(support_ws.slug, "spec_writer"), json={})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["api_key"].startswith("gpc_")
    assert body["definition_key"] == "spec_writer"
    assert "create_spec_section" in body["allowed_tools"]
    # the minted principal is bound → enforcement now applies to its key.
    from app.models.user import User
    agent = db.query(User).filter(User.username == body["username"]).first()
    assert agent.user_type == "agent"
    assert agent.agent_definition_key == "spec_writer"
    assert str(agent.agent_workspace_id) == str(support_ws.id)
    assert agent_authz.policy_for(db, agent) is not None


def test_mint_unknown_definition_404(client, support_ws):
    assert client.post(_mint(support_ws.slug, "does-not-exist"), json={}).status_code == 404


def test_mint_requires_owner(client, support_ws, make_user):
    client.set_user(make_user(user_type="human"))
    assert client.post(_mint(support_ws.slug, "spec_writer"), json={}).status_code == 403


def test_map_integrity_covers_builtin_capabilities():
    from app.models.agent_role import BUILTIN_ROLES

    mapped = set(ros_tools.TOOL_ROUTES.values())
    caps = {c for r in BUILTIN_ROLES.values() for c in r.get("capabilities", [])}
    missing = caps - mapped
    assert not missing, f"BUILTIN_ROLES capabilities not covered by TOOL_ROUTES: {missing}"


# ── agent-first P0.1: a doc_author agent can run the whole document workflow under enforce ──────

DOC_FLOW = [
    ("POST", "/api/v1/repos/{owner}/{repo}/documents"),                               # create_document
    ("POST", "/api/v1/repos/{owner}/{repo}/agent/documents/{doc_id}/revision"),       # update_document
    ("POST", "/api/v1/repos/{owner}/{repo}/folders"),                                 # create_folder
    ("POST", "/api/v1/repos/{owner}/{repo}/agent/documents/{doc_id}/folder"),         # move_document
    ("POST", "/api/v1/repos/{owner}/{repo}/issues/{n}/documents/{doc_id}"),           # link_document_to_issue
    ("PUT",  "/api/v1/repos/{owner}/{repo}/issues/{n}/documents/{doc_id}/primary"),   # set_primary_spec
    ("POST", "/api/v1/repos/{owner}/{repo}/documents/{doc_id}/request-review"),       # request_document_review
    ("POST", "/api/v1/runs/open"), ("POST", "/api/v1/runs/{run_id}/heartbeat"),       # run telemetry (baseline)
    ("POST", "/api/v1/runs/{run_id}/close"),
]


def test_doc_author_runs_document_workflow_under_enforce(db, agent_user, support_ws, monkeypatch):
    from app.models.agent_definition import AgentDefinition

    _mode(monkeypatch, "enforce")
    db.add(AgentDefinition(workspace_id=support_ws.id, key="doc_bot", display_name="Doc bot",
                           role_key="doc_author", tool_policy=[]))
    agent_user.agent_definition_key = "doc_bot"
    agent_user.agent_workspace_id = support_ws.id
    db.flush()

    for method, route in DOC_FLOW:
        agent_authz.enforce(db, agent_user, method, route)   # none may raise

    # …but the role still can't do what it wasn't granted (closing work, cutting releases).
    for method, route in [("POST", "/api/v1/repos/{owner}/{repo}/tasks/{id}/close"), ("POST", R_RELEASES)]:
        with pytest.raises(HTTPException) as e:
            agent_authz.enforce(db, agent_user, method, route)
        assert e.value.status_code == 403
