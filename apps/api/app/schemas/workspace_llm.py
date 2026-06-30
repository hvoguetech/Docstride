"""Schemas for per-workspace LLM credentials."""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel


class LLMCredentialsUpdate(BaseModel):
    """Set a workspace's Anthropic credentials. Each field: None keeps the current value;
    empty string clears it (falls back to the platform env key)."""
    anthropic_api_key: Optional[str] = None
    anthropic_model: Optional[str] = None


class LLMCredentialsStatus(BaseModel):
    """Masked status — never returns the key itself."""
    has_anthropic_key: bool
    anthropic_model: Optional[str] = None
    using_workspace_key: bool       # True when this workspace's own key is what gets used
    platform_key_available: bool    # whether a platform env key exists as fallback
