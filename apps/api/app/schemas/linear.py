"""Schemas for the Linear integration (per-workspace OAuth connect + discovery)."""

from typing import Optional

from pydantic import BaseModel


class LinearConnectionStatus(BaseModel):
    """Per-workspace Linear connection state for the Settings UI."""
    configured: bool                       # platform OAuth client id/secret present
    connected: bool                        # this workspace has a token on file
    org_id: Optional[str] = None
    org_name: Optional[str] = None
    scope: Optional[str] = None
    authorize_url: Optional[str] = None    # "Connect Linear" URL when configured


class LinearTeam(BaseModel):
    """A Linear team a Repository can bind to (the mapping picker)."""
    id: str
    name: str
    key: Optional[str] = None


class LinearWorkflowState(BaseModel):
    """A team's workflow state — the options for building a status_map."""
    id: str
    name: str
    type: Optional[str] = None
    position: Optional[float] = None
