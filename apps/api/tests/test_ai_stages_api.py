"""Per-stage AI config API (epic #356): superadmin admin routes + owner override routes,
with validation-on-save and the disable/precedence guards."""

import json

import pytest

STAGE = "spec_scoring"


@pytest.fixture(autouse=True)
def _stub_validation(monkeypatch):
    monkeypatch.setattr("app.api.ai_stages.validate_provider_key", lambda *a, **k: None)


def _admin_base(ws):
    return f"/api/v1/admin/ai-stages/workspaces/{ws.id}/stages"


def _owner_base(ws):
    return f"/api/v1/workspaces/{ws.slug}/ai-stages"


def _make_super(db, owner):
    owner.is_superadmin = True
    db.flush()


# ── admin (superadmin) ──────────────────────────────────────────────────────────

def test_admin_route_requires_superadmin(client, support_ws):
    # default client user (owner) is NOT a superadmin
    resp = client.put(f"{_admin_base(support_ws)}/{STAGE}", json={"provider": "anthropic", "api_key": "k"})
    assert resp.status_code == 403


def test_admin_set_stage_then_owner_sees_admin_source(client, db, owner, support_ws):
    _make_super(db, owner)
    resp = client.put(f"{_admin_base(support_ws)}/{STAGE}",
                      json={"provider": "anthropic", "model": "claude-x", "api_key": "sk-admin"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["has_key"] is True and body["provider"] == "anthropic" and body["model"] == "claude-x"
    assert "sk-admin" not in json.dumps(body)

    # Owner's effective view resolves to the admin config.
    eff = {s["stage"]: s for s in client.get(_owner_base(support_ws)).json()}
    assert eff[STAGE]["available"] is True and eff[STAGE]["source"] == "admin"


def test_admin_invalid_key_rejected(client, db, owner, support_ws, monkeypatch):
    _make_super(db, owner)
    def boom(provider, key):
        from app.services.llm_validation import LLMKeyError
        raise LLMKeyError("bad")
    monkeypatch.setattr("app.api.ai_stages.validate_provider_key", boom)
    resp = client.put(f"{_admin_base(support_ws)}/{STAGE}", json={"provider": "anthropic", "api_key": "bad"})
    assert resp.status_code == 422


def test_admin_unknown_stage_404(client, db, owner, support_ws):
    _make_super(db, owner)
    assert client.put(f"{_admin_base(support_ws)}/not_a_stage", json={"api_key": "k"}).status_code == 404


# ── owner overrides ───────────────────────────────────────────────────────────────

def test_owner_override_beats_admin(client, db, owner, support_ws):
    _make_super(db, owner)
    client.put(f"{_admin_base(support_ws)}/{STAGE}", json={"provider": "anthropic", "api_key": "sk-admin"})
    resp = client.put(f"{_owner_base(support_ws)}/{STAGE}", json={"provider": "anthropic", "api_key": "sk-owner"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["source"] == "owner"


def test_owner_cannot_enable_hard_disabled(client, db, owner, support_ws):
    _make_super(db, owner)
    client.put(f"{_admin_base(support_ws)}/{STAGE}", json={"disabled": True})
    resp = client.put(f"{_owner_base(support_ws)}/{STAGE}", json={"provider": "anthropic", "api_key": "sk-owner"})
    assert resp.status_code == 409


def test_owner_effective_unconfigured(client, support_ws):
    eff = {s["stage"]: s for s in client.get(_owner_base(support_ws)).json()}
    assert eff[STAGE]["available"] is False and eff[STAGE]["source"] == "none"


def test_owner_clear_override_falls_back(client, db, owner, support_ws):
    _make_super(db, owner)
    client.put(f"{_admin_base(support_ws)}/{STAGE}", json={"provider": "anthropic", "api_key": "sk-admin"})
    client.put(f"{_owner_base(support_ws)}/{STAGE}", json={"provider": "anthropic", "api_key": "sk-owner"})
    assert client.delete(f"{_owner_base(support_ws)}/{STAGE}").status_code == 204
    eff = {s["stage"]: s for s in client.get(_owner_base(support_ws)).json()}
    assert eff[STAGE]["source"] == "admin"  # back to admin config


def test_owner_route_requires_owner(client, support_ws, make_user):
    client.set_user(make_user(user_type="human"))
    assert client.get(_owner_base(support_ws)).status_code == 403


# ── admin: list workspaces + apply-to-all ─────────────────────────────────────────

def test_admin_list_workspaces(client, db, owner, support_ws):
    _make_super(db, owner)
    ids = {w["id"] for w in client.get("/api/v1/admin/ai-stages/workspaces").json()}
    assert str(support_ws.id) in ids


def test_admin_list_workspaces_forbidden_for_non_super(client, support_ws):
    assert client.get("/api/v1/admin/ai-stages/workspaces").status_code == 403


def test_apply_all_sets_every_stage(client, db, owner, support_ws):
    _make_super(db, owner)
    resp = client.put(f"/api/v1/admin/ai-stages/workspaces/{support_ws.id}/apply-all",
                      json={"provider": "anthropic", "model": "claude-x", "api_key": "sk-all"})
    assert resp.status_code == 200, resp.text
    rows = resp.json()
    assert len(rows) >= 10
    assert all(r["has_key"] and r["provider"] == "anthropic" and r["model"] == "claude-x" for r in rows)
