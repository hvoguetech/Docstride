"""Pydantic schemas for workspace skills."""

from datetime import datetime
from typing import Optional
import uuid

from pydantic import BaseModel, Field


class SkillSummary(BaseModel):
    """Skill without its body — for discovery/listing (name + when-to-use)."""
    id: uuid.UUID
    workspace_id: uuid.UUID
    slug: str
    name: str
    description: str
    is_active: bool = True
    version: int = 1
    updated_at: datetime

    class Config:
        from_attributes = True


class SkillResponse(SkillSummary):
    """Full skill including its markdown body."""
    body: str = ""
    created_at: datetime


class SkillCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=160)
    slug: Optional[str] = Field(None, max_length=80, description="Stable key; derived from name if omitted")
    description: str = Field(..., min_length=1, description="When to use this skill (trigger)")
    body: str = Field("", description="SKILL.md markdown body")
    is_active: bool = True


class SkillUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=160)
    description: Optional[str] = Field(None, min_length=1)
    body: Optional[str] = None
    is_active: Optional[bool] = None


class SkillBundleResponse(BaseModel):
    """Location of the workspace's skills.tar.gz in the shared bucket (the key the runner
    orchestrator reads) + how many active skills it contains."""
    workspace: str
    key: str                          # workspaces/<wsId>/skills.tar.gz
    storage_configured: bool
    skill_count: int = 0
    download_url: Optional[str] = None   # presigned GET (debugging / non-orchestrator clients)
