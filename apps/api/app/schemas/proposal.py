"""Schemas for the AI-PM proposals governance API (atlas #361, Phase 1)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class ProposalCreate(BaseModel):
    """Propose something (agent or human). Stays ``pending`` until a human decides.

    A proposal must name a ``repository_id`` and/or ``workspace_id`` (both nullable on the row,
    but at least one is required so the record is scoped + accessible)."""

    kind: str
    payload: Optional[dict] = None
    rationale: Optional[str] = None
    repository_id: Optional[uuid.UUID] = None
    workspace_id: Optional[uuid.UUID] = None
    expires_at: Optional[datetime] = None


class ProposalDecision(BaseModel):
    """A human's accept/reject on a pending proposal, with an optional reason (a training signal)."""

    decision: Literal["accepted", "rejected"]
    reason: Optional[str] = None


# ── typed payloads (per kind) — the contract producers write + enactment reads ──


class DecompositionStory(BaseModel):
    """One proposed child issue: a title (+ optional body) and the spec sections it implements."""

    title: str
    description: Optional[str] = None
    spec_section_ids: list[uuid.UUID] = Field(default_factory=list)


class DecompositionPlanPayload(BaseModel):
    """Payload for a ``decomposition_plan`` proposal: break a spec into child issues, each linked
    to the spec sections it covers, optionally under a parent (epic) issue."""

    parent_issue_number: Optional[int] = None
    stories: list[DecompositionStory] = Field(default_factory=list)


class DedupMergePayload(BaseModel):
    """Payload for a ``dedup_merge`` proposal (atlas #637, slice 2 of #629): fold one glossary term into
    another (the human-confirmed half). ``from_id``/``into_id`` are graph Term node ids (ns:term:<slug>)
    surfaced by ``/dedup``; ``canonical`` is the surviving label. On accept, an alias is persisted (so the
    merge survives the 6h reconcile) and the live graph is merged. Nothing merges until a human accepts."""

    namespace: str
    from_id: str
    into_id: str
    canonical: str
    from_label: str = ""
    into_label: str = ""


class ConflictResolutionPayload(BaseModel):
    """Payload for a ``conflict_resolution`` proposal (atlas #641, part of #629): declare the authoritative
    definition for a glossary term that #639 flagged as defined divergently across docs. ``term_id`` is the
    graph Term node id (ns:term:<slug>). On accept, a ``TermResolution`` is persisted (so detection stops
    re-surfacing it) and a governance Decision is recorded. Nothing changes until a human accepts."""

    namespace: str
    term_id: str
    label: str
    canonical_definition: str


class ProposalResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    repository_id: Optional[uuid.UUID] = None
    workspace_id: Optional[uuid.UUID] = None
    kind: str
    payload: Optional[dict] = None
    rationale: Optional[str] = None
    status: str
    proposed_by: Optional[uuid.UUID] = None
    decided_by: Optional[uuid.UUID] = None
    decision_reason: Optional[str] = None
    expires_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime
