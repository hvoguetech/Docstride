"""Schemas for per-stage AI config — admin (cross-workspace) + owner (self) write/read."""

from __future__ import annotations

from typing import Optional, List

from pydantic import BaseModel


class StageConfigUpdate(BaseModel):
    """Admin sets a (workspace, stage) config. None keeps current; empty key clears it."""
    provider: Optional[str] = None
    model: Optional[str] = None
    api_key: Optional[str] = None
    disabled: Optional[bool] = None


class StageOverrideUpdate(BaseModel):
    """Owner overrides a stage for their workspace. None keeps current; empty key clears it."""
    provider: Optional[str] = None
    model: Optional[str] = None
    api_key: Optional[str] = None


class AdminStageStatus(BaseModel):
    """Admin-tier view of one stage for a workspace (keys masked)."""
    stage: str
    label: str
    kind: str
    provider: Optional[str] = None
    model: Optional[str] = None
    has_key: bool = False
    disabled: bool = False


class EffectiveStageStatus(BaseModel):
    """Owner-tier view — the effective resolution for one stage (keys masked)."""
    stage: str
    label: str
    kind: str
    available: bool
    source: str                       # owner | admin | disabled | none
    provider: Optional[str] = None
    model: Optional[str] = None
    has_owner_override: bool = False
    admin_disabled: bool = False
    reason: Optional[str] = None


class StageStatusList(BaseModel):
    stages: List[dict]


# ── Provider-tier (Option B: config is per provider, not per stage) ─────────────────

class ProviderConfigUpdate(BaseModel):
    """Admin sets a (workspace, provider) key. None keeps current; empty key clears it."""
    api_key: Optional[str] = None
    disabled: Optional[bool] = None


class ProviderOverrideUpdate(BaseModel):
    """Owner overrides a provider key for their workspace. Empty key clears it."""
    api_key: Optional[str] = None


class StageBrief(BaseModel):
    """View of one stage a provider slot covers — `model` is the effective (resolved) model."""
    stage: str
    label: str
    kind: str
    model: Optional[str] = None
    provider: Optional[str] = None    # EFFECTIVE provider (per-stage override → default)
    on_other_provider: bool = False   # true when this stage is pointed at a non-default provider
    overridden: bool = False          # true when an admin pinned a per-stage model
    disabled: bool = False            # true when this stage is hard-disabled (stage-specific)


class StageModelUpdate(BaseModel):
    """Per-stage override: switch the PROVIDER and/or pin a MODEL, and/or hard-disable just this
    stage (admin only for disable). The key still comes from the target provider's slot — no key
    here. A non-Anthropic provider requires a (LiteLLM-routable) model."""
    provider: Optional[str] = None
    model: Optional[str] = None
    disabled: Optional[bool] = None


class AdminProviderStatus(BaseModel):
    """Admin-tier view of one provider slot for a workspace (key masked)."""
    provider: str
    label: str
    kinds: List[str]
    stage_count: int
    stages: List[StageBrief] = []
    has_key: bool = False
    disabled: bool = False


class EffectiveProviderStatus(BaseModel):
    """Owner-tier view — the effective resolution for one provider slot (key masked)."""
    provider: str
    label: str
    kinds: List[str]
    stage_count: int
    stages: List[StageBrief] = []
    available: bool
    source: str                       # owner | admin | disabled | none
    has_owner_override: bool = False
    admin_disabled: bool = False
    reason: Optional[str] = None
