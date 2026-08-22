"""Per-stage AI config resolution — the 3-tier precedence (epic #356, P1 #357).

hard-disable → owner override → admin config → unconfigured (NO platform-env fallback)."""

import pytest

from app.core.crypto import encrypt_secret
from app.models.ai_stage import AIStageConfig, AIStageOverride
from app.services import ai_stage_resolver as R
from app.services import ai_stages


STAGE = "spec_scoring"


def _admin(db, ws, *, key=None, model=None, provider=None, disabled=False):
    row = AIStageConfig(workspace_id=ws.id, stage=STAGE, provider=provider, model=model,
                        api_key_enc=(encrypt_secret(key) if key else None), disabled=disabled)
    db.add(row); db.flush(); return row


def _owner(db, ws, *, key=None, model=None, provider=None):
    row = AIStageOverride(workspace_id=ws.id, stage=STAGE, provider=provider, model=model,
                          api_key_enc=(encrypt_secret(key) if key else None))
    db.add(row); db.flush(); return row


def test_unconfigured_is_unavailable_no_platform_fallback(db, support_ws, monkeypatch):
    # Even with platform env keys present, an unconfigured stage must NOT run.
    from app.core.config import settings
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "env-key", raising=False)
    res = R.resolve_stage(db, support_ws.id, STAGE)
    assert res.available is False and res.source == "none"
    assert res.api_key is None


def test_admin_config_used(db, support_ws):
    _admin(db, support_ws, key="admin-key", model="claude-x", provider="anthropic")
    res = R.resolve_stage(db, support_ws.id, STAGE)
    assert res.available is True and res.source == "admin"
    assert res.api_key == "admin-key" and res.model == "claude-x" and res.provider == "anthropic"


def test_owner_override_beats_admin(db, support_ws):
    _admin(db, support_ws, key="admin-key", model="admin-model")
    _owner(db, support_ws, key="owner-key", model="owner-model")
    res = R.resolve_stage(db, support_ws.id, STAGE)
    assert res.source == "owner" and res.api_key == "owner-key" and res.model == "owner-model"


def test_hard_disable_beats_everything(db, support_ws):
    _admin(db, support_ws, key="admin-key", disabled=True)
    _owner(db, support_ws, key="owner-key")  # owner has a key, but admin disabled the stage
    res = R.resolve_stage(db, support_ws.id, STAGE)
    assert res.available is False and res.source == "disabled"
    assert res.api_key is None


def test_admin_config_without_key_is_not_usable(db, support_ws):
    # A config row that only sets provider/model but no key ≠ usable; falls through to none.
    _admin(db, support_ws, provider="anthropic", model="claude-x")
    res = R.resolve_stage(db, support_ws.id, STAGE)
    assert res.available is False and res.source == "none"


def test_default_model_when_unset(db, support_ws):
    _admin(db, support_ws, key="admin-key", provider="anthropic")  # no model → stage default
    res = R.resolve_stage(db, support_ws.id, STAGE)
    assert res.available is True
    assert res.model == ai_stages.get_stage(STAGE).default_model


def test_unknown_stage_rejected(db, support_ws):
    with pytest.raises(ValueError):
        R.resolve_stage(db, support_ws.id, "not_a_stage")


def test_no_workspace_context(db):
    res = R.resolve_stage(db, None, STAGE)
    assert res.available is False and res.source == "none"


# ── per-provider key + per-stage model (Option-B: model decoupled from key) ──────

PROVIDER = "anthropic"   # spec_scoring's default provider


def _admin_slot(db, ws, *, key=None, model=None, disabled=False):
    row = AIStageConfig(workspace_id=ws.id, stage=PROVIDER, provider=PROVIDER, model=model,
                        api_key_enc=(encrypt_secret(key) if key else None), disabled=disabled)
    db.add(row); db.flush(); return row


def test_provider_slot_key_resolves_stage(db, support_ws):
    _admin_slot(db, support_ws, key="slot-key")
    res = R.resolve_stage(db, support_ws.id, STAGE)
    assert res.available is True and res.source == "admin" and res.api_key == "slot-key"
    assert res.model == ai_stages.get_stage(STAGE).default_model  # provider default model


def test_per_stage_model_overrides_but_inherits_slot_key(db, support_ws):
    _admin_slot(db, support_ws, key="slot-key")     # provider key
    _admin(db, support_ws, model="claude-haiku")     # per-stage MODEL pin, NO key
    res = R.resolve_stage(db, support_ws.id, STAGE)
    assert res.available is True and res.source == "admin"
    assert res.api_key == "slot-key"                 # key comes from the provider slot
    assert res.model == "claude-haiku"               # model from the per-stage pin


def test_per_stage_disable_with_slot_key(db, support_ws):
    _admin_slot(db, support_ws, key="slot-key")
    _admin(db, support_ws, disabled=True)            # per-stage hard-disable (no key)
    res = R.resolve_stage(db, support_ws.id, STAGE)
    assert res.available is False and res.source == "disabled"


def test_effective_model_helper(db, support_ws):
    _admin_slot(db, support_ws, key="slot-key")
    _admin(db, support_ws, model="claude-haiku")
    assert R.effective_model(db, support_ws.id, STAGE) == "claude-haiku"


def test_per_stage_provider_switch_uses_target_slot_key(db, support_ws):
    # Owner keys the OpenRouter slot and points spec_scoring at it (model-only per-stage row).
    db.add(AIStageOverride(workspace_id=support_ws.id, stage="openrouter", provider="openrouter",
                           api_key_enc=encrypt_secret("or-key")))
    db.add(AIStageOverride(workspace_id=support_ws.id, stage=STAGE, provider="openrouter",
                           model="openrouter/anthropic/claude-3.5-sonnet"))
    db.flush()
    res = R.resolve_stage(db, support_ws.id, STAGE)
    assert res.available is True and res.source == "owner"
    assert res.provider == "openrouter" and res.api_key == "or-key"
    assert res.model == "openrouter/anthropic/claude-3.5-sonnet"


def test_per_stage_switch_blocked_by_target_provider_disable(db, support_ws):
    # Admin-disabling the TARGET provider slot blocks a stage moved onto it (no sidestep).
    db.add(AIStageConfig(workspace_id=support_ws.id, stage="openrouter", provider="openrouter", disabled=True))
    db.add(AIStageOverride(workspace_id=support_ws.id, stage=STAGE, provider="openrouter", model="openrouter/x"))
    db.flush()
    res = R.resolve_stage(db, support_ws.id, STAGE)
    assert res.available is False and res.source == "disabled"


def test_superadmin_flag_defaults_false(db, make_user):
    u = make_user()
    db.flush()
    assert u.is_superadmin is False


# ── effective_creds: the transition-period platform fallback ─────────────────────

def test_effective_unconfigured_falls_back_when_flag_on(db, support_ws, monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, "AI_STAGE_PLATFORM_FALLBACK", True, raising=False)
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "env-key", raising=False)
    res = R.effective_creds(db, support_ws.id, STAGE)
    assert res.available is True and res.source == "platform" and res.api_key == "env-key"


def test_effective_unconfigured_unavailable_when_flag_off(db, support_ws, monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, "AI_STAGE_PLATFORM_FALLBACK", False, raising=False)
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "env-key", raising=False)
    res = R.effective_creds(db, support_ws.id, STAGE)
    assert res.available is False and res.source == "none"


def test_effective_disabled_never_falls_back(db, support_ws, monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, "AI_STAGE_PLATFORM_FALLBACK", True, raising=False)
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "env-key", raising=False)
    _admin(db, support_ws, key="admin-key", disabled=True)
    res = R.effective_creds(db, support_ws.id, STAGE)
    assert res.available is False and res.source == "disabled"  # hard-off beats the fallback


def test_effective_admin_config_wins_over_fallback(db, support_ws, monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, "AI_STAGE_PLATFORM_FALLBACK", True, raising=False)
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "env-key", raising=False)
    _admin(db, support_ws, key="admin-key")
    res = R.effective_creds(db, support_ws.id, STAGE)
    assert res.source == "admin" and res.api_key == "admin-key"
