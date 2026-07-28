"""Schemas for the external-tracker sync mapping (Repository ↔ external project)."""

from typing import Optional

from pydantic import BaseModel, Field


class SyncMappingIn(BaseModel):
    """Upsert a Repository↔external-project mapping (owner only). Maps are ATLAS-keyed:
    ``{atlas_value: external_value}`` for status/priority; ``{atlas_label: external_label}``
    for labels (identity fallback applies to unlisted labels)."""
    external_project_id: str
    external_project_name: Optional[str] = None
    status_map: Optional[dict] = None
    priority_map: Optional[dict] = None
    label_map: Optional[dict] = None
    direction: str = "both"                 # both | push | pull
    auto_close_policy: str = "human_gated"  # human_gated | auto | ignore
    enabled: bool = True


class SyncMappingOut(BaseModel):
    id: str
    provider: str
    external_project_id: str
    external_project_name: Optional[str] = None
    status_map: dict = Field(default_factory=dict)
    priority_map: dict = Field(default_factory=dict)
    label_map: dict = Field(default_factory=dict)
    direction: str
    auto_close_policy: str
    enabled: bool


class ResyncResult(BaseModel):
    enqueued: int
    truncated: bool = False   # True when the repo had more issues than the resync cap


class ExternalProjectOut(BaseModel):
    """A project/team on the external side (the mapping picker)."""
    id: str
    name: str
    key: Optional[str] = None


class ExternalStateOut(BaseModel):
    """A workflow state of an external project (status_map options)."""
    id: str
    name: str
    type: Optional[str] = None
