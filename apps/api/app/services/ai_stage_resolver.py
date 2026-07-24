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

from dataclasses import dataclass
from typing import Optional

from sqlalchemy.orm import Session

from ..core.config import settings
from ..core.crypto import decrypt_secret
from ..models.ai_stage import AIStageConfig, AIStageOverride
from ..models.repository import Repository
from . import ai_stages


@dataclass
class StageResolution:
    stage: str
    available: bool
    source: str                      # 'owner' | 'admin' | 'disabled' | 'none'
    provider: Optional[str] = None
    model: Optional[str] = None
    api_key: Optional[str] = None
    reason: Optional[str] = None     # human-readable when not available


def _slot(db: Session, model_cls, workspace_id, stage: str, provider: str):
    """Config row for a stage: an exact (workspace, stage) row wins as an advanced
    escape hatch, otherwise the per-(workspace, provider) slot the stage inherits from.
    Config is normally set per provider — the slot rows carry stage == provider key."""
    exact = (
        db.query(model_cls)
        .filter(model_cls.workspace_id == workspace_id, model_cls.stage == stage)
        .first()
    )
    if exact is not None:
        return exact
    return (
        db.query(model_cls)
        .filter(model_cls.workspace_id == workspace_id, model_cls.stage == provider)
        .first()
    )


def resolve_stage(db: Session, workspace_id, stage: str) -> StageResolution:
    st = ai_stages.get_stage(stage)  # raises ValueError on unknown stage

    if workspace_id is None:
        return StageResolution(stage=stage, available=False, source="none",
                               reason="no workspace context")

    provider = st.default_provider
    admin = _slot(db, AIStageConfig, workspace_id, stage, provider)
    # 1. Hard-disable — a cost cap the owner cannot bypass.
    if admin is not None and admin.disabled:
        return StageResolution(stage=stage, available=False, source="disabled",
                               reason="disabled by platform admin")

    # 2. Owner override.
    override = _slot(db, AIStageOverride, workspace_id, stage, provider)
    if override is not None and override.api_key_enc:
        return StageResolution(
            stage=stage, available=True, source="owner",
            provider=override.provider or st.default_provider,
            model=override.model or st.default_model or None,
            api_key=decrypt_secret(override.api_key_enc),
        )

    # 3. Admin config.
    if admin is not None and admin.api_key_enc:
        return StageResolution(
            stage=stage, available=True, source="admin",
            provider=admin.provider or st.default_provider,
            model=admin.model or st.default_model or None,
            api_key=decrypt_secret(admin.api_key_enc),
        )

    # 4. Unconfigured — no platform-env fallback.
    return StageResolution(stage=stage, available=False, source="none",
                           reason="no key configured for this stage (owner must set one)")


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
        return res
    # source == "none" (unconfigured, not disabled)
    if settings.AI_STAGE_PLATFORM_FALLBACK:
        st = ai_stages.get_stage(stage)
        key, model = _platform_env(st)
        if key:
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
