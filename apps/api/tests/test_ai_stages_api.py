"""Per-provider AI config API (epic #356, Option-B consolidation): superadmin admin routes
+ owner override routes, keyed by provider, with validation-on-save + disable/precedence."""

import json

import pytest

PROVIDER = "anthropic"


@pytest.fixture(autouse=True)
def _stub_validation(monkeypatch):
    monkeypatch.setattr("app.api.ai_stages.validate_provider_key", lambda *a, **k: None)


def _admin_base(ws):
    return f"/api/v1/admin/ai-stages/workspaces/{ws.id}/providers"


def _owner_base(ws):
    return f"/api/v1/workspaces/{ws.slug}/ai-stages"


def _make_super(db, owner):
    owner.is_superadmin = True
    db.flush()


# ── admin (superadmin) ──────────────────────────────────────────────────────────

def test_admin_route_requires_superadmin(client, support_ws):
    # default client user (owner) is NOT a superadmin
    resp = client.put(f"{_admin_base(support_ws)}/{PROVIDER}", json={"api_key": "k"})
    assert resp.status_code == 403


def test_admin_set_provider_then_owner_sees_admin_source(client, db, owner, support_ws):
    _make_super(db, owner)
    resp = client.put(f"{_admin_base(support_ws)}/{PROVIDER}", json={"api_key": "sk-admin"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["has_key"] is True and body["provider"] == PROVIDER
    assert "sk-admin" not in json.dumps(body)

    # Owner's effective view resolves that provider to the admin config.
    eff = {p["provider"]: p for p in client.get(_owner_base(support_ws)).json()}
    assert eff[PROVIDER]["available"] is True and eff[PROVIDER]["source"] == "admin"


def test_admin_invalid_key_rejected(client, db, owner, support_ws, monkeypatch):
    _make_super(db, owner)
    def boom(provider, key):
        from app.services.llm_validation import LLMKeyError
        raise LLMKeyError("bad")
    monkeypatch.setattr("app.api.ai_stages.validate_provider_key", boom)
    resp = client.put(f"{_admin_base(support_ws)}/{PROVIDER}", json={"api_key": "bad"})
    assert resp.status_code == 422


def test_admin_unknown_provider_404(client, db, owner, support_ws):
    _make_super(db, owner)
    assert client.put(f"{_admin_base(support_ws)}/not_a_provider", json={"api_key": "k"}).status_code == 404


def test_admin_list_providers_returns_all(client, db, owner, support_ws):
    _make_super(db, owner)
    rows = client.get(_admin_base(support_ws)).json()
    assert {r["provider"] for r in rows} == {"anthropic", "openai", "google", "openrouter", "onyx"}
    assert all("stage_count" in r and "kinds" in r and "stages" in r for r in rows)


# ── admin per-stage model override ────────────────────────────────────────────────

def _stage_url(ws, stage):
    return f"/api/v1/admin/ai-stages/workspaces/{ws.id}/stages/{stage}"


def test_admin_pin_stage_model(client, db, owner, support_ws):
    _make_super(db, owner)
    client.put(f"{_admin_base(support_ws)}/{PROVIDER}", json={"api_key": "sk-admin"})  # provider key
    resp = client.put(_stage_url(support_ws, "spec_scoring"), json={"model": "claude-haiku-4-5"})
    assert resp.status_code == 200, resp.text
    sc = {s["stage"]: s for s in resp.json()["stages"]}["spec_scoring"]
    assert sc["model"] == "claude-haiku-4-5" and sc["overridden"] is True


def test_admin_reset_stage_model(client, db, owner, support_ws):
    _make_super(db, owner)
    client.put(_stage_url(support_ws, "spec_scoring"), json={"model": "claude-haiku-4-5"})
    assert client.delete(_stage_url(support_ws, "spec_scoring")).status_code == 204
    anth = {p["provider"]: p for p in client.get(_admin_base(support_ws)).json()}["anthropic"]
    sc = {s["stage"]: s for s in anth["stages"]}["spec_scoring"]
    assert sc["overridden"] is False


def test_admin_stage_model_unknown_stage_404(client, db, owner, support_ws):
    _make_super(db, owner)
    assert client.put(_stage_url(support_ws, "not_a_stage"), json={"model": "x"}).status_code == 404


# ── owner overrides ───────────────────────────────────────────────────────────────

def test_owner_override_beats_admin(client, db, owner, support_ws):
    _make_super(db, owner)
    client.put(f"{_admin_base(support_ws)}/{PROVIDER}", json={"api_key": "sk-admin"})
    resp = client.put(f"{_owner_base(support_ws)}/{PROVIDER}", json={"api_key": "sk-owner"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["source"] == "owner"


def test_owner_cannot_enable_hard_disabled(client, db, owner, support_ws):
    _make_super(db, owner)
    client.put(f"{_admin_base(support_ws)}/{PROVIDER}", json={"disabled": True})
    resp = client.put(f"{_owner_base(support_ws)}/{PROVIDER}", json={"api_key": "sk-owner"})
    assert resp.status_code == 409


def test_owner_effective_unconfigured(client, support_ws):
    eff = {p["provider"]: p for p in client.get(_owner_base(support_ws)).json()}
    assert eff[PROVIDER]["available"] is False and eff[PROVIDER]["source"] == "none"


def test_owner_clear_override_falls_back(client, db, owner, support_ws):
    _make_super(db, owner)
    client.put(f"{_admin_base(support_ws)}/{PROVIDER}", json={"api_key": "sk-admin"})
    client.put(f"{_owner_base(support_ws)}/{PROVIDER}", json={"api_key": "sk-owner"})
    assert client.delete(f"{_owner_base(support_ws)}/{PROVIDER}").status_code == 204
    eff = {p["provider"]: p for p in client.get(_owner_base(support_ws)).json()}
    assert eff[PROVIDER]["source"] == "admin"  # back to admin config


def test_owner_route_requires_owner(client, support_ws, make_user):
    client.set_user(make_user(user_type="human"))
    assert client.get(_owner_base(support_ws)).status_code == 403


# ── per-stage provider switch (multi-provider) ──────────────────────────────────────

def test_gateway_providers_are_key_slots(client, support_ws):
    """google/openrouter have no default stages — they surface as 'llm' key slots owners point to."""
    eff = {p["provider"]: p for p in client.get(_owner_base(support_ws)).json()}
    for p in ("google", "openrouter"):
        assert eff[p]["stage_count"] == 0 and "llm" in eff[p]["kinds"]
        assert eff[p]["available"] is False and eff[p]["source"] == "none"


def test_owner_switch_stage_provider_and_model(client, db, owner, support_ws):
    # Owner keys the OpenRouter slot, then points chat_intent at it with a (vendor/model) id.
    assert client.put(f"{_owner_base(support_ws)}/openrouter", json={"api_key": "sk-or"}).status_code == 200
    resp = client.put(f"{_owner_base(support_ws)}/stage/chat_intent",
                      json={"provider": "openrouter", "model": "anthropic/claude-3.5-sonnet"})
    assert resp.status_code == 200, resp.text
    # The stage still lists under its home (anthropic) card, flagged on_other_provider, with the
    # server-normalized routable id, and now resolves to the owner's OpenRouter key.
    eff = {p["provider"]: p for p in client.get(_owner_base(support_ws)).json()}
    ci = {s["stage"]: s for s in eff["anthropic"]["stages"]}["chat_intent"]
    assert ci["provider"] == "openrouter" and ci["on_other_provider"] is True
    assert ci["model"] == "openrouter/anthropic/claude-3.5-sonnet"


def test_owner_non_anthropic_requires_model(client, support_ws):
    resp = client.put(f"{_owner_base(support_ws)}/stage/chat_intent", json={"provider": "google"})
    assert resp.status_code == 422


def test_owner_cannot_switch_non_llm_stage(client, support_ws):
    # dedup is an embedding stage — provider switching is LLM-only.
    resp = client.put(f"{_owner_base(support_ws)}/stage/dedup", json={"provider": "openrouter", "model": "x"})
    assert resp.status_code == 422


def test_owner_reset_stage_restores_default_provider(client, db, owner, support_ws):
    client.put(f"{_owner_base(support_ws)}/openrouter", json={"api_key": "sk-or"})
    client.put(f"{_owner_base(support_ws)}/stage/chat_intent",
               json={"provider": "openrouter", "model": "openai/gpt-4o"})
    assert client.delete(f"{_owner_base(support_ws)}/stage/chat_intent").status_code == 204
    eff = {p["provider"]: p for p in client.get(_owner_base(support_ws)).json()}
    ci = {s["stage"]: s for s in eff["anthropic"]["stages"]}["chat_intent"]
    assert ci["on_other_provider"] is False and ci["provider"] == "anthropic"


# ── admin: list workspaces ────────────────────────────────────────────────────────

def test_admin_list_workspaces(client, db, owner, support_ws):
    _make_super(db, owner)
    ids = {w["id"] for w in client.get("/api/v1/admin/ai-stages/workspaces").json()}
    assert str(support_ws.id) in ids


def test_admin_list_workspaces_forbidden_for_non_super(client, support_ws):
    assert client.get("/api/v1/admin/ai-stages/workspaces").status_code == 403
