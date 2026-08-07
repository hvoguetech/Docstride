"""Schemas for the Agents control-plane API (spec 6162984c, M1)."""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class AgentSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    key: str
    display_name: str
    description: str = ""
    node_type: str
    enabled: bool
    runtime: str
    is_builtin: bool


class AgentResponse(AgentSummary):
    role_key: Optional[str] = None
    prompt_key: Optional[str] = None
    skill_slugs: list[str] = Field(default_factory=list)
    model: Optional[str] = None
    tool_policy: list[str] = Field(default_factory=list)


class AgentCreate(BaseModel):
    key: str
    display_name: str
    description: str = ""
    node_type: str = "custom"
    role_key: Optional[str] = None
    prompt_key: Optional[str] = None
    skill_slugs: list[str] = Field(default_factory=list)
    model: Optional[str] = None
    tool_policy: list[str] = Field(default_factory=list)
    enabled: bool = True
    runtime: str = "spec_agent"


class AgentUpdate(BaseModel):
    display_name: Optional[str] = None
    description: Optional[str] = None
    node_type: Optional[str] = None
    role_key: Optional[str] = None
    prompt_key: Optional[str] = None
    skill_slugs: Optional[list[str]] = None
    model: Optional[str] = None
    tool_policy: Optional[list[str]] = None
    enabled: Optional[bool] = None
    runtime: Optional[str] = None


class EffectiveConfigResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    agent: AgentResponse
    prompt: Optional[dict] = None       # {system, preamble, version, scope} or None
    skills: list[dict] = Field(default_factory=list)
    model: Optional[str] = None
    tool_policy: list[str] = Field(default_factory=list)
