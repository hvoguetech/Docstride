"""Schemas for the agent-role catalog (governed capability presets)."""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field


class AgentRoleResponse(BaseModel):
    key: str
    label: str
    description: str = ""
    capabilities: list[str] = Field(default_factory=list)
    is_builtin: bool
    pipeline: bool = False


class AgentRoleCreate(BaseModel):
    key: str
    label: str
    description: str = ""
    capabilities: list[str] = Field(default_factory=list)


class AgentRoleUpdate(BaseModel):
    label: Optional[str] = None
    description: Optional[str] = None
    capabilities: Optional[list[str]] = None
