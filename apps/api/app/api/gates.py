"""Transition gate API routes."""

from typing import List
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..core.access import ensure_repo_access
from ..middleware.auth import get_current_user
from ..models.user import User
from ..models.repository import Repository
from ..models.gate import TransitionGate
from ..schemas.gate import (
    TransitionGateCreate,
    TransitionGateUpdate,
    TransitionGateResponse,
)

router = APIRouter()


AVAILABLE_CONDITIONS = [
    {
        "type": "document_approved",
        "name": "Specific document approved",
        "description": "A document matching the title must have review_status = approved",
        "params": [
            {"key": "title_contains", "label": "Document title contains", "type": "text"}
        ],
    },
    {
        "type": "all_docs_approved",
        "name": "All documents approved",
        "description": "Every document linked to the issue must be approved",
        "params": [],
    },
    {
        "type": "has_linked_pr",
        "name": "Has linked pull request",
        "description": "Issue must have a linked PR",
        "params": [
            {
                "key": "state",
                "label": "PR state (optional)",
                "type": "select",
                "options": ["open", "closed", "merged"],
            }
        ],
    },
    {
        "type": "has_linked_document",
        "name": "Has linked document",
        "description": "Issue must have at least one document attached",
        "params": [],
    },
    {
        "type": "all_comments_resolved",
        "name": "All comments resolved",
        "description": "All comments on linked documents must be resolved",
        "params": [],
    },
    {
        "type": "has_assignee",
        "name": "Has assignee",
        "description": "Issue must have at least one person assigned",
        "params": [],
    },
    {
        "type": "ci_passed",
        "name": "CI quality gate passed",
        "description": (
            "Every required CI stage's latest run must pass. Enforced when the repo's "
            "ci_gate_mode is 'block'; advisory (annotate) otherwise."
        ),
        "params": [],
    },
]


def get_repository_or_404(
    owner: str, repo: str, db: Session, current_user: User
) -> Repository:
    """Get repository and check permissions."""
    repository = (
        db.query(Repository)
        .join(User, Repository.owner_id == User.id)
        .filter(User.username == owner, Repository.name == repo)
        .first()
    )

    if not repository:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found"
        )

    ensure_repo_access(repository, current_user, db)

    return repository


# Metadata endpoint (before parameterized routes)

@router.get("/conditions", response_model=List[dict])
async def list_conditions(
    owner: str,
    repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List available gate condition types with descriptions and parameters."""
    get_repository_or_404(owner, repo, db, current_user)
    return AVAILABLE_CONDITIONS


# CRUD endpoints

@router.get("", response_model=List[TransitionGateResponse])
async def list_gates(
    owner: str,
    repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List all transition gates in a repository."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    gates = (
        db.query(TransitionGate)
        .filter(TransitionGate.repository_id == repository.id)
        .order_by(TransitionGate.created_at.desc())
        .all()
    )

    return [TransitionGateResponse.from_orm(gate) for gate in gates]


@router.post("", response_model=TransitionGateResponse, status_code=status.HTTP_201_CREATED)
async def create_gate(
    owner: str,
    repo: str,
    gate_data: TransitionGateCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a new transition gate."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    gate = TransitionGate(
        repository_id=repository.id,
        name=gate_data.name,
        description=gate_data.description,
        from_state=gate_data.from_state,
        to_state=gate_data.to_state,
        conditions=gate_data.conditions,
    )

    db.add(gate)
    db.commit()
    db.refresh(gate)

    return TransitionGateResponse.from_orm(gate)


@router.patch("/{gate_id}", response_model=TransitionGateResponse)
async def update_gate(
    owner: str,
    repo: str,
    gate_id: str,
    gate_data: TransitionGateUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update a transition gate."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    gate = (
        db.query(TransitionGate)
        .filter(
            TransitionGate.id == gate_id,
            TransitionGate.repository_id == repository.id,
        )
        .first()
    )

    if not gate:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Transition gate not found"
        )

    update_dict = gate_data.model_dump(exclude_unset=True)
    for field, value in update_dict.items():
        setattr(gate, field, value)

    db.commit()
    db.refresh(gate)

    return TransitionGateResponse.from_orm(gate)


@router.delete("/{gate_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_gate(
    owner: str,
    repo: str,
    gate_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a transition gate."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    gate = (
        db.query(TransitionGate)
        .filter(
            TransitionGate.id == gate_id,
            TransitionGate.repository_id == repository.id,
        )
        .first()
    )

    if not gate:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Transition gate not found"
        )

    db.delete(gate)
    db.commit()
