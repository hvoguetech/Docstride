"""Linked Commit API routes — the commit-level analogue of linked_prs."""

from typing import List
from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..core.access import ensure_repo_access
from ..middleware.auth import get_current_user_or_api_key
from ..models.user import User
from ..models.repository import Repository
from ..models.issue import Issue
from ..models.linked_commit import LinkedCommit
from ..schemas.linked_commit import LinkedCommitCreate, LinkedCommitResponse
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


@router.get("", response_model=List[LinkedCommitResponse])
async def list_linked_commits(
    owner: str,
    repo: str,
    number: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """List commits linked to an issue (newest first)."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    issue = get_issue_or_404(repository.id, number, db)

    linked = db.query(LinkedCommit)\
        .filter(LinkedCommit.issue_id == issue.id)\
        .order_by(LinkedCommit.created_at.desc())\
        .all()

    return [LinkedCommitResponse.from_orm(c) for c in linked]


@router.post("", response_model=LinkedCommitResponse, status_code=status.HTTP_201_CREATED)
async def link_commit(
    owner: str,
    repo: str,
    number: int,
    data: LinkedCommitCreate,
    response: Response,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Link a git commit to an issue.

    Idempotent: linking the same commit (same issue + commit_sha) again updates the
    existing link in place (200) rather than creating a duplicate (201)."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    issue = get_issue_or_404(repository.id, number, db)

    # issue_id is optional; when supplied it must match the issue resolved by number.
    if data.issue_id is not None and data.issue_id != issue.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="issue_id does not match the issue for this number",
        )

    existing = db.query(LinkedCommit).filter(
        LinkedCommit.issue_id == issue.id,
        LinkedCommit.commit_sha == data.commit_sha,
    ).first()

    if existing is not None:
        # Re-link == refresh the mutable metadata; don't duplicate the row or the event.
        existing.message = data.message
        existing.author = data.author
        existing.commit_url = data.commit_url
        existing.branch = data.branch
        existing.pr_number = data.pr_number
        existing.committed_at = data.committed_at
        _snapshot_inputs(db, issue, current_user, existing)
        db.commit()
        db.refresh(existing)
        response.status_code = status.HTTP_200_OK
        return LinkedCommitResponse.from_orm(existing)

    fields = data.dict()
    fields["issue_id"] = issue.id
    linked = LinkedCommit(
        **fields,
        repository_id=repository.id,
    )
    db.add(linked)
    # Surface the link on the issue's activity trail (like artifacts / PRs / AC changes)
    # so it shows up in the timeline, not only the standalone linked-commits list.
    activity_log.record_event(
        db, "commit_linked", issue=issue, repository_id=repository.id,
        actor=current_user.username, actor_id=current_user.id,
        new_value=linked.commit_sha,
        comment=f"commit {linked.commit_sha[:8]} linked",
    )
    _snapshot_inputs(db, issue, current_user, linked)
    db.commit()
    db.refresh(linked)

    return LinkedCommitResponse.from_orm(linked)


def _snapshot_inputs(db: Session, issue, user, commit) -> None:
    """Record which file versions + spec revisions this commit was built from (agents; part I)."""
    from ..services import issue_files
    issue_files.snapshot(db, issue, user, kind="commit", ref=commit.commit_sha, url=commit.commit_url)


@router.delete("/{commit_id}", status_code=status.HTTP_204_NO_CONTENT)
async def unlink_commit(
    owner: str,
    repo: str,
    number: int,
    commit_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Unlink a commit from an issue."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    issue = get_issue_or_404(repository.id, number, db)

    linked = db.query(LinkedCommit).filter(
        LinkedCommit.id == commit_id,
        LinkedCommit.issue_id == issue.id,
    ).first()

    if not linked:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Linked commit not found",
        )

    db.delete(linked)
    db.commit()

    return
