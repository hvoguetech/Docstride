"""Linked Pull Request API routes."""

from typing import List
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..middleware.auth import get_current_user
from ..models.user import User
from ..models.repository import Repository
from ..models.issue import Issue
from ..models.linked_pr import LinkedPullRequest
from ..schemas.linked_pr import LinkedPRCreate, LinkedPRResponse

router = APIRouter()


def get_repository_or_404(owner: str, repo: str, db: Session, current_user: User) -> Repository:
    """Get repository and check permissions."""
    repository = db.query(Repository)\
        .join(User, Repository.owner_id == User.id)\
        .filter(User.username == owner, Repository.name == repo)\
        .first()

    if not repository:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Repository not found",
        )

    if repository.owner_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied",
        )

    return repository


def get_issue_or_404(repository_id, number: int, db: Session) -> Issue:
    """Get issue by number within a repository."""
    issue = db.query(Issue).filter(
        Issue.repository_id == repository_id,
        Issue.number == number,
    ).first()

    if not issue:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Issue not found",
        )

    return issue


@router.get("", response_model=List[LinkedPRResponse])
async def list_linked_prs(
    owner: str,
    repo: str,
    number: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List linked pull requests for an issue."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    issue = get_issue_or_404(repository.id, number, db)

    linked_prs = db.query(LinkedPullRequest)\
        .filter(LinkedPullRequest.issue_id == issue.id)\
        .order_by(LinkedPullRequest.created_at.desc())\
        .all()

    return [LinkedPRResponse.from_orm(pr) for pr in linked_prs]


@router.post("", response_model=LinkedPRResponse, status_code=status.HTTP_201_CREATED)
async def link_pr(
    owner: str,
    repo: str,
    number: int,
    pr_data: LinkedPRCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Link a pull request to an issue."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    issue = get_issue_or_404(repository.id, number, db)

    # Verify the issue_id in the payload matches the issue found by number
    if pr_data.issue_id != issue.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="issue_id does not match the issue for this number",
        )

    linked_pr = LinkedPullRequest(
        **pr_data.dict(),
        repository_id=repository.id,
    )
    db.add(linked_pr)
    db.commit()
    db.refresh(linked_pr)

    return LinkedPRResponse.from_orm(linked_pr)


@router.delete("/{pr_id}", status_code=status.HTTP_204_NO_CONTENT)
async def unlink_pr(
    owner: str,
    repo: str,
    number: int,
    pr_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Unlink a pull request from an issue."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    issue = get_issue_or_404(repository.id, number, db)

    linked_pr = db.query(LinkedPullRequest).filter(
        LinkedPullRequest.id == pr_id,
        LinkedPullRequest.issue_id == issue.id,
    ).first()

    if not linked_pr:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Linked pull request not found",
        )

    db.delete(linked_pr)
    db.commit()

    return
