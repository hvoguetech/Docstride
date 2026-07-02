"""Schemas for the Tech Stack Profile (docs/architecture-artifact-plan.md §6.2).

A *fragment* is {providers: {prov: {services: [...]}}, capabilities: {cap: ["prov:Svc"]}}.
Workspace profiles carry a fragment; repo overrides carry {add, exclude} fragments.
"""

from __future__ import annotations

from typing import Dict, List

from pydantic import BaseModel, Field


class ProviderServices(BaseModel):
    services: List[str] = Field(default_factory=list)


class TechStackFragment(BaseModel):
    providers: Dict[str, ProviderServices] = Field(default_factory=dict)
    capabilities: Dict[str, List[str]] = Field(default_factory=dict)
    stacks: Dict[str, List[str]] = Field(default_factory=dict)  # category → [framework names]

    def to_data(self) -> dict:
        return {
            "providers": {p: {"services": v.services} for p, v in self.providers.items()},
            "capabilities": {c: list(vals) for c, vals in self.capabilities.items()},
            "stacks": {cat: list(names) for cat, names in self.stacks.items()},
        }


class RepoOverride(BaseModel):
    add: TechStackFragment = Field(default_factory=TechStackFragment)
    exclude: TechStackFragment = Field(default_factory=TechStackFragment)

    def to_data(self) -> dict:
        return {"add": self.add.to_data(), "exclude": self.exclude.to_data()}


class ProposeRequest(BaseModel):
    """Agent-proposes wizard path: infer a palette fragment from free text."""
    description: str = ""


class ExtractRequest(BaseModel):
    """Extract-from-code path: infer the stack from a GitHub repo's manifests."""
    owner: str
    repo: str


class ResolvedPalette(BaseModel):
    """The effective palette for a repo (or a workspace's own fragment)."""
    providers: Dict[str, ProviderServices] = Field(default_factory=dict)
    capabilities: Dict[str, List[str]] = Field(default_factory=dict)
    stacks: Dict[str, List[str]] = Field(default_factory=dict)  # category → [framework names]
    palette: List[str] = Field(default_factory=list)   # flattened "prov:Svc" ids
    suggested_capabilities: List[str] = Field(default_factory=list)
    # Built-in provider → service → capabilities knowledge, so the wizard can
    # pre-populate services and show auto-derived capabilities (no manual mapping).
    catalog: Dict[str, Dict[str, List[str]]] = Field(default_factory=dict)
    # Popular application stacks by category, for the wizard's stack pickers.
    stack_catalog: Dict[str, List[str]] = Field(default_factory=dict)
