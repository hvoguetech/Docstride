"""Agent-key safety (docs/agent-readiness-plan.md, M3): key expiry + last use, retiring unscoped agent
keys, per-key and per-tool rate limits, writes fail closed when enforcement breaks, and the delegation
ceiling (an agent never reaches more than its creator).

These requests authenticate with a real ``gpc_`` key (the auth dependency is NOT overridden).
DB-backed; skips when the dev Postgres is unreachable (conftest)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException

from app.core.config import settings
from app.core.security import generate_api_key, set_user_api_key
from app.services import key_guard


@pytest.fixture()
def keyed(db, monkeypatch):
    """TestClient with the real auth path (only get_db is overridden) + an isolated limiter."""
    from fastapi.testclient import TestClient
    from app.core.database import get_db
    from app.main import app

    def _db():
        yield db

    app.dependency_overrides[get_db] = _db
    key_guard.reset_local_counters()
    monkeypatch.setattr(key_guard, "_redis_client", lambda: None)   # deterministic in-process counters
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def _key(db, user, **fields):
    k = generate_api_key()
    set_user_api_key(user, k)
    for f, v in fields.items():
        setattr(user, f, v)
    db.flush()
    return {"X-API-Key": k}


def _plan_url(repo, issue):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/issues/{issue.number}/plan"


def _progress_url(repo, issue):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/issues/{issue.number}/progress"


# ── M3.1 expiry + last use ───────────────────────────────────────────────────────

def test_expired_key_is_refused(keyed, db, repo, owner, make_issue):
    issue = make_issue()
    h = _key(db, owner, api_key_expires_at=datetime.now(timezone.utc) - timedelta(minutes=1))
    r = keyed.get(_plan_url(repo, issue), headers=h)
    assert r.status_code == 401 and "expired" in r.json()["detail"]


def test_valid_key_records_last_use(keyed, db, repo, owner, make_issue):
    issue = make_issue()
    h = _key(db, owner, api_key_expires_at=datetime.now(timezone.utc) + timedelta(days=30))
    assert keyed.get(_plan_url(repo, issue), headers=h).status_code == 200
    db.refresh(owner)
    assert owner.api_key_last_used_at is not None


def test_mint_and_rotate_set_expiry(client, db, support_ws, monkeypatch):
    from app.api import agents as agents_api, members as members_api
    monkeypatch.setattr(members_api, "_require_member_admin", lambda ws, u: None)
    r = client.post(f"/api/v1/workspaces/{support_ws.slug}/agents/spec_writer/mint-key",
                    json={"label": "ci bot", "expires_in_days": 30})
    assert r.status_code == 201, r.text
    exp = datetime.fromisoformat(r.json()["expires_at"])
    assert timedelta(days=29) < exp - datetime.now(timezone.utc) <= timedelta(days=30)

    username = r.json()["username"]
    monkeypatch.setattr(members_api, "get_user_roles", lambda *a, **k: ["agent"])
    rot = client.post(f"/api/v1/workspaces/{support_ws.slug}/members/agents/{username}/rotate-key",
                      json={"expires_in_days": 7})
    assert rot.status_code == 200, rot.text
    assert datetime.fromisoformat(rot.json()["expires_at"]) - datetime.now(timezone.utc) <= timedelta(days=7)


# ── M3.4 unscoped agent keys ─────────────────────────────────────────────────────

def test_unscoped_agent_key_warns_then_is_retired(keyed, db, repo, make_issue, agent_user, monkeypatch):
    import app.api.issues as issues_api
    monkeypatch.setattr(issues_api, "ensure_repo_access", lambda *a, **k: None)
    issue = make_issue()
    h = _key(db, agent_user)
    ok = keyed.get(_plan_url(repo, issue), headers=h)
    assert ok.status_code == 200 and ok.headers.get("Deprecation") == "true"

    monkeypatch.setattr(settings, "UNBOUND_AGENT_KEYS_CUTOFF", "2026-01-01")
    gone = keyed.get(_plan_url(repo, issue), headers=h)
    assert gone.status_code == 401 and "retired" in gone.json()["detail"]


def test_scoped_agent_key_has_no_deprecation(keyed, db, repo, make_issue, agent_user, support_ws, monkeypatch):
    import app.api.issues as issues_api
    monkeypatch.setattr(issues_api, "ensure_repo_access", lambda *a, **k: None)
    monkeypatch.setattr(settings, "AGENT_TOOL_ENFORCEMENT", "off")
    monkeypatch.setattr(settings, "UNBOUND_AGENT_KEYS_CUTOFF", "2026-01-01")
    issue = make_issue()
    h = _key(db, agent_user, agent_definition_key="developer", agent_workspace_id=support_ws.id)
    r = keyed.get(_plan_url(repo, issue), headers=h)
    assert r.status_code == 200 and "Deprecation" not in r.headers


# ── M3.3 rate limits + fail closed ──────────────────────────────────────────────

def test_per_key_rate_limit(keyed, db, repo, owner, make_issue, monkeypatch):
    monkeypatch.setattr(settings, "AGENT_KEY_RATE_LIMIT_RPM", 3)
    issue = make_issue()
    h = _key(db, owner)
    codes = [keyed.get(_plan_url(repo, issue), headers=h).status_code for _ in range(4)]
    assert codes[:3] == [200, 200, 200] and codes[3] == 429
    last = keyed.get(_plan_url(repo, issue), headers=h)
    assert int(last.headers["Retry-After"]) >= 1


def test_per_tool_write_limit(keyed, db, repo, owner, make_issue, monkeypatch):
    monkeypatch.setattr(settings, "AGENT_KEY_RATE_LIMIT_RPM", 0)
    monkeypatch.setattr(settings, "AGENT_TOOL_WRITE_RPM", 2)
    issue = make_issue()
    issue.is_locked, issue.locked_by_id = True, owner.id   # key callers report only on work they hold
    h = _key(db, owner)
    codes = [keyed.post(_progress_url(repo, issue), headers=h, json={"summary": f"step {i}"}).status_code
             for i in range(3)]
    assert codes == [201, 201, 429]
    assert keyed.get(_plan_url(repo, issue), headers=h).status_code == 200   # reads aren't tool-limited


def test_writes_fail_closed_when_enforcement_breaks(keyed, db, repo, make_issue, agent_user, support_ws, monkeypatch):
    import app.api.issues as issues_api
    import app.api.agent_journal as journal_api
    from app.services import agent_authz
    monkeypatch.setattr(issues_api, "ensure_repo_access", lambda *a, **k: None)
    monkeypatch.setattr(settings, "AGENT_TOOL_ENFORCEMENT", "enforce")

    def _boom(*a, **k):
        raise RuntimeError("policy store down")
    monkeypatch.setattr(agent_authz, "policy_for", _boom)
    issue = make_issue()
    h = _key(db, agent_user, agent_definition_key="developer", agent_workspace_id=support_ws.id)
    assert keyed.get(_plan_url(repo, issue), headers=h).status_code == 200          # reads fail open
    assert keyed.post(_progress_url(repo, issue), headers=h, json={"summary": "x"}).status_code == 503


# ── M3.2 delegation ceiling ─────────────────────────────────────────────────────

def _ws_repo(db, owner_id, ws_id):
    import uuid
    from app.models.repository import Repository, RepositoryVisibility
    r = Repository(owner_id=owner_id, name=f"r-{uuid.uuid4().hex[:8]}", visibility=RepositoryVisibility.PRIVATE,
                   workspace_id=ws_id)
    db.add(r)
    db.flush()
    return r


def test_agent_cannot_reach_beyond_its_creator(db, make_user, support_ws, monkeypatch):
    from app.core import access
    creator = make_user(user_type="human")
    agent = make_user(user_type="agent")
    agent.created_by_id = creator.id
    db.flush()
    repo = _ws_repo(db, support_ws.owner_id, support_ws.id)
    roles = {agent.username: ["agent"], creator.username: []}
    monkeypatch.setattr(access, "workspace_roles", lambda db, u, ws: roles.get(u.username, []))

    with pytest.raises(HTTPException) as e:
        access.ensure_repo_access(repo, agent, db)
    assert e.value.status_code == 403 and creator.username in e.value.detail
    assert repo.id not in access.accessible_repo_ids_for_user(db, agent)

    roles[creator.username] = ["user"]           # the creator gains access → so does the agent
    access.ensure_repo_access(repo, agent, db)
    assert repo.id in access.accessible_repo_ids_for_user(db, agent)


def test_humans_and_creatorless_agents_unchanged(db, make_user, support_ws, monkeypatch):
    from app.core import access
    human = make_user(user_type="human")
    legacy = make_user(user_type="agent")            # no created_by → no ceiling (grandfathered)
    repo = _ws_repo(db, support_ws.owner_id, support_ws.id)
    monkeypatch.setattr(access, "workspace_roles", lambda db, u, ws: ["user"])
    access.ensure_repo_access(repo, human, db)
    access.ensure_repo_access(repo, legacy, db)


def test_telemetry_is_never_rate_limited(monkeypatch):
    monkeypatch.setattr(settings, "AGENT_KEY_RATE_LIMIT_RPM", 1)
    monkeypatch.setattr(key_guard, "_redis_client", lambda: None)
    key_guard.reset_local_counters()
    u = type("U", (), {"id": "telemetry-user"})()
    for _ in range(5):
        key_guard.rate_limit(u, "POST", "/api/v1/telemetry/events")
        key_guard.rate_limit(u, "POST", "/api/v1/runs/{run_id}/heartbeat")
