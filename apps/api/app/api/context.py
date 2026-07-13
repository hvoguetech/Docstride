"""Context supply chain — retrieval contract API (Phase 1).

POST /context/assemble : given a task query + token budget, return the most relevant,
current, authoritative slice of context that fits, in priority order.
POST /context/reindex  : (re)build chunks for all documents in the repository.
"""

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..core.access import ensure_repo_access
from ..middleware.auth import get_current_user_or_api_key
from ..models.user import User
from ..models.repository import Repository
from ..models.document import Document
from ..services import context_assembly, chunking, direction_reuse

router = APIRouter()


def _get_repository_or_404(owner: str, repo: str, db: Session, current_user: User) -> Repository:
    repository = db.query(Repository) \
        .join(User, Repository.owner_id == User.id) \
        .filter(User.username == owner, Repository.name == repo) \
        .first()
    if not repository:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")
    ensure_repo_access(repository, current_user, db)
    return repository


class PinnedItem(BaseModel):
    title: Optional[str] = None
    content: str


class AssembleRequest(BaseModel):
    query: str = Field("", description="Task description used for relevance ranking")
    budget_tokens: int = Field(6000, ge=1, le=200000, description="Hard token ceiling for the result")
    types: Optional[List[str]] = Field(None, description="Restrict to context types; defaults to durable_knowledge|decision|working_state")
    pinned: Optional[List[PinnedItem]] = Field(None, description="Always-included content (e.g. the task itself)")


@router.post("/assemble")
async def assemble_context(
    owner: str,
    repo: str,
    data: AssembleRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Assemble a budgeted, ranked context window for the repository."""
    repository = _get_repository_or_404(owner, repo, db, current_user)
    try:
        return context_assembly.assemble(
            db,
            repository_id=repository.id,
            workspace_id=repository.workspace_id,
            query=data.query,
            budget_tokens=data.budget_tokens,
            types=data.types,
            pinned=[p.model_dump() for p in data.pinned] if data.pinned else None,
        )
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


@router.get("/directions")
async def repository_directions(
    owner: str,
    repo: str,
    subtypes: str = Query(
        "steer,interrupt",
        description=(
            "Comma-separated message subtypes to mine: kickoff | steer | interrupt. "
            "Defaults to steer,interrupt (the reusable course-corrections); add kickoff "
            "to fold in opening asks."
        ),
    ),
    min_occurrences: int = Query(
        1, ge=1,
        description="Keep only directions seen at least this many times. 1 = every "
        "captured direction (a recent digest); 2+ = recurring only.",
    ),
    limit: int = Query(50, ge=1, le=500),
    since_days: Optional[int] = Query(
        None, ge=1, description="Restrict to directions captured in the trailing N days."
    ),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Reusable, ranked digest of the directions humans have given agents working this repo.

    The reuse half of the telemetry directions feature (capture is on
    ``agent_trace_events.message_subtype``): a fresh run can pull "what people here keep
    telling agents to do" instead of the human re-typing the same steer every session."""
    repository = _get_repository_or_404(owner, repo, db, current_user)
    subs = [s.strip() for s in subtypes.split(",") if s.strip()]
    try:
        return direction_reuse.recurring_directions(
            db,
            repository_id=repository.id,
            subtypes=subs or None,
            min_occurrences=min_occurrences,
            limit=limit,
            since_days=since_days,
        )
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


class PromoteDirectionRequest(BaseModel):
    text: str = Field(..., min_length=1, description="The direction to promote into standing guidance")
    title: Optional[str] = Field(None, description="Optional title; defaults to a slug of the text")
    scope: str = Field("repo", description="'repo' (local) or 'workspace' (shared across the workspace)")


@router.post("/directions/promote")
async def promote_direction(
    owner: str,
    repo: str,
    data: PromoteDirectionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Promote a recurring direction into a durable-knowledge context unit so it flows through
    ``assemble_context`` for future runs.

    Creating the unit is execution work (agents may do it, like ``create_document``);
    ``authored_by_type`` records who promoted it. A human elevates it to top retrieval
    authority via the existing document-verify flow. Idempotent by title."""
    repository = _get_repository_or_404(owner, repo, db, current_user)
    try:
        doc, created = direction_reuse.promote_direction(
            db, repository, current_user, text=data.text, title=data.title, scope=data.scope
        )
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    ctype = doc.context_type.value if hasattr(doc.context_type, "value") else str(doc.context_type)
    return {
        "document_id": str(doc.id),
        "title": doc.title,
        "context_type": ctype,
        "scope": "workspace" if doc.workspace_id else "repo",
        "created": created,
        "verified_by_human": bool(doc.verified_by_human),
    }


@router.post("/reindex")
async def reindex_repository_chunks(
    owner: str,
    repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """(Re)build retrieval chunks for every document in the repository."""
    repository = _get_repository_or_404(owner, repo, db, current_user)
    docs = db.query(Document).filter(Document.repository_id == repository.id).all()
    total = 0
    for d in docs:
        total += chunking.reindex_document(db, d)
    db.commit()
    return {"documents": len(docs), "chunks": total}
