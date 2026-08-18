"""On-accept enactment for proposals (atlas #361, AI-PM Phase 1).

The difference between "the AI suggested X" and "a human approved X and it happened". Called from
``POST /proposals/{id}/decide`` when a human ACCEPTS, in the SAME transaction as the accept — so the
accept and its enactment commit together or not at all (auto-enact). One handler per kind; a kind
with no handler is a no-op (the accept is still recorded, but nothing is materialized). A handler
raises ``HTTPException`` on an invalid/inapplicable payload, and the caller rolls the accept back —
so you can never "accept" a proposal that can't actually be carried out.
"""

from __future__ import annotations

import logging
from typing import Callable, Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..models.user import User
from ..models.repository import Repository
from ..models.issue import Issue
from ..models.document import SpecSection
from ..models.proposal import Proposal
from ..models.term_alias import TermAlias
from ..models.term_resolution import TermResolution
from ..schemas.proposal import DecompositionPlanPayload, DedupMergePayload, ConflictResolutionPayload
from . import issue_graph, semantica_ingest

logger = logging.getLogger(__name__)


def apply_accepted_proposal(db: Session, proposal: Proposal, actor: User) -> Optional[dict]:
    """Enact an accepted proposal by kind. Returns a result dict (recorded on the proposal under
    ``payload['_enacted']``) or ``None`` if the kind has no enactment yet. Raises ``HTTPException``
    on a payload that can't be carried out — the caller then rolls the accept back."""
    handler = _HANDLERS.get(proposal.kind)
    if handler is None:
        return None
    return handler(db, proposal, actor)


def _apply_decomposition_plan(db: Session, proposal: Proposal, actor: User) -> dict:
    """Create one child issue per story, each linked to the spec sections it covers, optionally
    under a parent (epic) issue. Mirrors the create-from-plan pattern: one max-read + local
    increment for the number (no unique constraint on (repo, number)); ``issue_graph.set_parent``
    for parentage; ``SpecSection.linked_issue_id`` for coverage."""
    if proposal.repository_id is None:
        raise HTTPException(
            status_code=422, detail="decomposition_plan must be a repository-scoped proposal"
        )
    try:
        payload = DecompositionPlanPayload.model_validate(proposal.payload or {})
    except Exception as exc:  # pydantic ValidationError → 422
        raise HTTPException(status_code=422, detail=f"invalid decomposition_plan payload: {exc}")
    if not payload.stories:
        raise HTTPException(status_code=422, detail="decomposition_plan has no stories")

    repo = db.query(Repository).filter(Repository.id == proposal.repository_id).first()
    if repo is None:
        raise HTTPException(status_code=404, detail="Repository not found")

    parent_issue = None
    if payload.parent_issue_number is not None:
        parent_issue = (
            db.query(Issue)
            .filter(Issue.repository_id == repo.id, Issue.number == payload.parent_issue_number)
            .first()
        )
        if parent_issue is None:
            raise HTTPException(
                status_code=422,
                detail=f"parent issue #{payload.parent_issue_number} not found in this repository",
            )

    # No unique constraint on (repository_id, number) — read the max once, increment locally
    # (flushed-but-uncommitted rows are already the new max within this session).
    row = (
        db.query(Issue.number)
        .filter(Issue.repository_id == repo.id)
        .order_by(Issue.number.desc())
        .first()
    )
    n = row[0] if row else 0

    created: list[dict] = []
    for story in payload.stories:
        n += 1
        issue = Issue(
            repository_id=repo.id,
            number=n,
            title=story.title[:255],
            body=story.description or None,
            type="task",
            author_id=actor.id,
            created_via="human",
        )
        db.add(issue)
        db.flush()  # populate issue.id
        if parent_issue is not None:
            issue_graph.set_parent(db, issue.id, parent_issue.id, created_by=actor.id)
        linked: list[str] = []
        for sid in story.spec_section_ids:
            section = db.query(SpecSection).filter(SpecSection.id == sid).first()
            if section is not None:
                section.linked_issue_id = issue.id
                linked.append(str(sid))
        created.append(
            {"issue_number": n, "issue_id": str(issue.id), "linked_sections": linked}
        )

    db.flush()
    return {
        "kind": "decomposition_plan",
        "parent_issue_number": payload.parent_issue_number,
        "created_issues": created,
    }


def _apply_dedup_merge(db: Session, proposal: Proposal, actor: User) -> dict:
    """Fold one glossary term into another (atlas #637, slice 2 of #629) — the human-confirmed dedup
    merge. Two effects: (1) persist a per-workspace ``TermAlias`` — the AUTHORITATIVE record, re-applied
    on every reindex so the merge survives the 6h reconcile; (2) best-effort merge the LIVE graph now
    (repoint MENTIONS, drop the absorbed node) for instant effect. A graph-svc hiccup does NOT fail the
    accept: the alias is the source of truth and the next reconcile applies it regardless."""
    if proposal.workspace_id is None:
        raise HTTPException(status_code=422, detail="dedup_merge must be a workspace-scoped proposal")
    try:
        payload = DedupMergePayload.model_validate(proposal.payload or {})
    except Exception as exc:  # pydantic ValidationError → 422
        raise HTTPException(status_code=422, detail=f"invalid dedup_merge payload: {exc}")
    if not payload.from_id or not payload.into_id or payload.from_id == payload.into_id:
        raise HTTPException(status_code=422, detail="dedup_merge needs distinct, non-empty from_id/into_id")

    # (1) Persist the alias — idempotent on (workspace_id, alias_term_id); re-approving retargets it.
    existing = (
        db.query(TermAlias)
        .filter(TermAlias.workspace_id == proposal.workspace_id,
                TermAlias.alias_term_id == payload.from_id)
        .first()
    )
    if existing is None:
        db.add(TermAlias(
            workspace_id=proposal.workspace_id,
            alias_term_id=payload.from_id, canonical_term_id=payload.into_id,
            alias_label=(payload.from_label or payload.from_id)[:200],
            canonical_label=payload.canonical[:200],
            created_by=actor.id, reason=proposal.rationale,
        ))
    else:
        existing.canonical_term_id = payload.into_id
        existing.canonical_label = payload.canonical[:200]
    db.flush()

    # (2) Instant-gratification live merge — the alias already guarantees eventual consistency, so a
    # graph-svc failure is logged + deferred, never fatal to the human's accept.
    try:
        graph = semantica_ingest.graph_merge(
            payload.namespace, payload.from_id, payload.into_id, payload.canonical)
    except Exception as exc:
        logger.warning("dedup_merge live graph merge failed (alias persisted; reconcile will apply): %s", exc)
        graph = {"status": "deferred", "error": str(exc)}

    return {"kind": "dedup_merge",
            "alias": {"from": payload.from_id, "into": payload.into_id, "canonical": payload.canonical},
            "graph": graph}


def _apply_conflict_resolution(db: Session, proposal: Proposal, actor: User) -> dict:
    """Resolve a divergent-definition conflict (atlas #641, part of #629) — persist the authoritative
    definition a human declared for a term. The ``TermResolution`` is the durable record: detection
    (#639) skips resolved term_ids, so the conflict stops being re-surfaced across reconciles. The
    governance Decision is auto-captured by the caller (``record_proposal_decision``) — no graph
    mutation, since the graph is a derived read-model. Idempotent on (workspace_id, term_id)."""
    if proposal.workspace_id is None:
        raise HTTPException(status_code=422, detail="conflict_resolution must be a workspace-scoped proposal")
    try:
        payload = ConflictResolutionPayload.model_validate(proposal.payload or {})
    except Exception as exc:  # pydantic ValidationError → 422
        raise HTTPException(status_code=422, detail=f"invalid conflict_resolution payload: {exc}")
    if not payload.term_id or not payload.canonical_definition.strip():
        raise HTTPException(status_code=422, detail="conflict_resolution needs a term_id and a canonical_definition")

    existing = (
        db.query(TermResolution)
        .filter(TermResolution.workspace_id == proposal.workspace_id,
                TermResolution.term_id == payload.term_id)
        .first()
    )
    if existing is None:
        db.add(TermResolution(
            workspace_id=proposal.workspace_id,
            term_id=payload.term_id, label=(payload.label or payload.term_id)[:200],
            canonical_definition=payload.canonical_definition,
            created_by=actor.id, reason=proposal.rationale,
        ))
    else:
        existing.canonical_definition = payload.canonical_definition
        existing.label = (payload.label or existing.label)[:200]
    db.flush()

    return {"kind": "conflict_resolution",
            "resolution": {"term_id": payload.term_id, "label": payload.label,
                           "canonical_definition": payload.canonical_definition}}


_HANDLERS: dict[str, Callable[[Session, Proposal, User], dict]] = {
    "decomposition_plan": _apply_decomposition_plan,
    "dedup_merge": _apply_dedup_merge,
    "conflict_resolution": _apply_conflict_resolution,
}
