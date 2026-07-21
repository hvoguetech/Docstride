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


def resolve_stage(db: Session, workspace_id, stage: str) -> StageResolution:
    st = ai_stages.get_stage(stage)  # raises ValueError on unknown stage

    if workspace_id is None:
        return StageResolution(stage=stage, available=False, source="none",
                               reason="no workspace context")

    admin = (
        db.query(AIStageConfig)
        .filter(AIStageConfig.workspace_id == workspace_id, AIStageConfig.stage == stage)
        .first()
    )
    # 1. Hard-disable — a cost cap the owner cannot bypass.
    if admin is not None and admin.disabled:
        return StageResolution(stage=stage, available=False, source="disabled",
                               reason="disabled by platform admin")

    # 2. Owner override.
    override = (
        db.query(AIStageOverride)
        .filter(AIStageOverride.workspace_id == workspace_id, AIStageOverride.stage == stage)
        .first()
    )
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
