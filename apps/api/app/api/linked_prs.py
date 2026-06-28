"""Linked Pull Request API routes."""

from typing import List
from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..core.access import ensure_repo_access
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..models.user import User
from ..models.repository import Repository
from ..models.issue import Issue
from ..models.linked_pr import LinkedPullRequest
from ..schemas.linked_pr import LinkedPRCreate, LinkedPRResponse
from ..services import activity_log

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

    ensure_repo_access(repository, current_user, db)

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
    current_user: User = Depends(get_current_user_or_api_key),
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
    response: Response,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Link a pull request to an issue.

    Idempotent: linking the same PR (same issue + github_pr_number) again updates the
    existing link in place (200) rather than creating a duplicate (201)."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    issue = get_issue_or_404(repository.id, number, db)

    # issue_id is optional; when supplied it must match the issue resolved by number.
    # When omitted (the agent path), derive it from the resolved issue.
    if pr_data.issue_id is not None and pr_data.issue_id != issue.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="issue_id does not match the issue for this number",
        )

    existing = db.query(LinkedPullRequest).filter(
        LinkedPullRequest.issue_id == issue.id,
        LinkedPullRequest.github_pr_number == pr_data.github_pr_number,
    ).first()

    if existing is not None:
        # Re-link == refresh the mutable PR metadata; don't duplicate the row or the event.
        existing.github_pr_url = pr_data.github_pr_url
        existing.title = pr_data.title
        existing.state = pr_data.state
        existing.author = pr_data.author
        existing.branch = pr_data.branch
        db.commit()
        db.refresh(existing)
        response.status_code = status.HTTP_200_OK
        return LinkedPRResponse.from_orm(existing)

    fields = pr_data.dict()
    fields["issue_id"] = issue.id
    linked_pr = LinkedPullRequest(
        **fields,
        repository_id=repository.id,
    )
    db.add(linked_pr)
    # Surface the link on the issue's activity trail (like artifacts / section / AC
    # changes) so it shows up in the timeline, not only the standalone linked-PRs list.
    activity_log.record_event(
        db, "pr_linked", issue=issue, repository_id=repository.id,
        actor=current_user.username, actor_id=current_user.id,
        new_value=linked_pr.github_pr_url,
        comment=f"PR #{linked_pr.github_pr_number} ({linked_pr.state}) linked",
    )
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
    current_user: User = Depends(get_current_user_or_api_key),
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
