"""Resolve provider/model/key for a (workspace, stage) — the 3-tier precedence (epic #356).

Order, highest first:
  1. admin **hard-disable** (AIStageConfig.disabled)  → OFF, beats everything incl. the owner.
  2. **owner** override (AIStageOverride with a key)   → use the owner's provider/model/key.
  3. **admin** config (AIStageConfig with a key)        → use the admin's provider/model/key.
  4. otherwise → **unconfigured**: unavailable. There is deliberately NO platform-env
     fallback — an unconfigured stage never silently bills the platform key (cost lever).

Consumers call ``resolve_stage`` and run the activity only when ``available`` is true.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional

from sqlalchemy.orm import Session

from ..core.config import settings
from ..core.crypto import decrypt_secret
from ..models.ai_stage import AIStageConfig, AIStageOverride
from ..models.repository import Repository
from . import ai_stages

logger = logging.getLogger(__name__)


def _set_proxy_context(db: Session, workspace_id) -> None:
    """Best-effort: stash the workspace's slug + LiteLLM virtual key into the proxy contextvar so
    the LLM seams bill spend to (and enforce the budget of) THIS workspace's key. No-op unless the
    proxy is on; never raises (attribution must never break resolution)."""
    try:
        from . import llm_proxy
        if workspace_id is None or not llm_proxy.enabled():
            return
        from ..models.workspace import Workspace
        ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
        if ws is None:
            return
        enc = getattr(ws, "llm_virtual_key_enc", None)
        llm_proxy.set_workspace_context(ws.slug, decrypt_secret(enc) if enc else None)
    except Exception:
        logger.debug("could not set llm proxy context", exc_info=True)


@dataclass
class StageResolution:
    stage: str
    available: bool
    source: str                      # 'owner' | 'admin' | 'disabled' | 'none'
    provider: Optional[str] = None
    model: Optional[str] = None
    api_key: Optional[str] = None
    reason: Optional[str] = None     # human-readable when not available


def _row(db: Session, model_cls, workspace_id, key: str):
    """Fetch the (workspace, key) config row, where key is either a stage or a provider."""
    return (
        db.query(model_cls)
        .filter(model_cls.workspace_id == workspace_id, model_cls.stage == key)
        .first()
    )


def _first_model(*rows, default):
    """Model precedence: the most-specific/highest-tier row that pins a model wins."""
    for r in rows:
        if r is not None and r.model:
            return r.model
    return default or None


def _first_key_row(*rows):
    for r in rows:
        if r is not None and r.api_key_enc:
            return r
    return None


def resolve_stage(db: Session, workspace_id, stage: str) -> StageResolution:
    st = ai_stages.get_stage(stage)  # raises ValueError on unknown stage

    if workspace_id is None:
        return StageResolution(stage=stage, available=False, source="none",
                               reason="no workspace context")

    # PROVIDER can be switched per-STAGE (the per-stage picker writes ``provider`` on the override
    # row); the KEY still comes from that provider's slot, and the MODEL can be pinned per-stage.
    # So the effective provider is the per-stage override's provider (owner beats admin) and only
    # falls back to the stage's registry default — this is what lets an owner point, say,
    # spec_writer at OpenRouter while chat_intent stays on Anthropic.
    admin_stage = _row(db, AIStageConfig, workspace_id, stage)
    owner_stage = _row(db, AIStageOverride, workspace_id, stage)
    provider = ((owner_stage.provider if owner_stage else None)
                or (admin_stage.provider if admin_stage else None)
                or st.default_provider)
    admin_slot = _row(db, AIStageConfig, workspace_id, provider)
    owner_slot = _row(db, AIStageOverride, workspace_id, provider)

    # 1. Hard-disable (stage-specific or provider-wide) — a cost cap the owner cannot bypass.
    if (admin_stage is not None and admin_stage.disabled) or (admin_slot is not None and admin_slot.disabled):
        return StageResolution(stage=stage, available=False, source="disabled",
                               reason="disabled by platform admin")

    model = _first_model(owner_stage, owner_slot, admin_stage, admin_slot, default=st.default_model)

    # 2. Owner key (per-stage beats per-provider).
    okrow = _first_key_row(owner_stage, owner_slot)
    if okrow is not None:
        return StageResolution(stage=stage, available=True, source="owner",
                               provider=okrow.provider or st.default_provider,
                               model=model, api_key=decrypt_secret(okrow.api_key_enc))

    # 3. Admin key.
    akrow = _first_key_row(admin_stage, admin_slot)
    if akrow is not None:
        return StageResolution(stage=stage, available=True, source="admin",
                               provider=akrow.provider or st.default_provider,
                               model=model, api_key=decrypt_secret(akrow.api_key_enc))

    # 4. Unconfigured — no platform-env fallback.
    return StageResolution(stage=stage, available=False, source="none",
                           reason="no key configured for this stage (owner must set one)")


def effective_model(db: Session, workspace_id, stage: str) -> Optional[str]:
    """The model a stage resolves to (per-stage pin → provider-slot → registry default) —
    independent of availability, for the read-only stage breakdown in the dashboards."""
    st = ai_stages.get_stage(stage)
    if workspace_id is None:
        return st.default_model or None
    return _first_model(
        _row(db, AIStageOverride, workspace_id, stage),
        _row(db, AIStageOverride, workspace_id, st.default_provider),
        _row(db, AIStageConfig, workspace_id, stage),
        _row(db, AIStageConfig, workspace_id, st.default_provider),
        default=st.default_model,
    )


def resolve_stage_for_repository(db: Session, repository: Optional[Repository], stage: str) -> StageResolution:
    ws_id = repository.workspace_id if repository is not None else None
    return resolve_stage(db, ws_id, stage)


def _platform_env(stage) -> tuple[Optional[str], Optional[str]]:
    """Platform env (key, model) for a stage's default provider — the transition fallback."""
    p = stage.default_provider
    if p == "anthropic":
        return settings.ANTHROPIC_API_KEY, (stage.default_model or settings.SPEC_EXTRACTION_MODEL)
    if p == "openai":
        return settings.OPENAI_API_KEY, (stage.default_model or settings.DEDUP_EMBEDDING_MODEL)
    if p == "google":
        return getattr(settings, "GOOGLE_API_KEY", None) or getattr(settings, "GEMINI_API_KEY", None), None
    if p == "openrouter":
        return getattr(settings, "OPENROUTER_API_KEY", None), None
    if p == "onyx":
        return getattr(settings, "ONYX_API_KEY", None), None
    return None, None


def effective_creds(db: Session, workspace_id, stage: str) -> StageResolution:
    """resolve_stage + the transition-period platform fallback (epic #356 rollout).

    Consumers call THIS (not resolve_stage) so they run during rollout: a hard-disabled
    stage is always off; an *unconfigured* stage (source 'none') falls back to the platform
    env key while ``settings.AI_STAGE_PLATFORM_FALLBACK`` is on, and is unavailable once it's
    flipped off (the cost policy). Owner/admin configs always win over the fallback."""
    res = resolve_stage(db, workspace_id, stage)
    if res.available or res.source == "disabled":
        if res.available:
            _set_proxy_context(db, workspace_id)  # bill/enforce against this workspace's key
        return res
    # source == "none" (unconfigured, not disabled)
    if settings.AI_STAGE_PLATFORM_FALLBACK:
        st = ai_stages.get_stage(stage)
        key, model = _platform_env(st)
        if key:
            _set_proxy_context(db, workspace_id)
            return StageResolution(stage=stage, available=True, source="platform",
                                   provider=st.default_provider, model=model, api_key=key)
    return res


def effective_creds_for_repository(db: Session, repository: Optional[Repository], stage: str) -> StageResolution:
    ws_id = repository.workspace_id if repository is not None else None
    return effective_creds(db, ws_id, stage)


def effective_creds_for_document(db: Session, document, stage: str) -> StageResolution:
    repo = (db.query(Repository).filter(Repository.id == document.repository_id).first()
            if document is not None else None)
    return effective_creds_for_repository(db, repo, stage)
