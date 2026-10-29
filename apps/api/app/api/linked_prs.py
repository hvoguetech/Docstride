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
from ..models.document import Document, DocumentRevision
from ..schemas.linked_pr import LinkedPRCreate, LinkedPRResponse
from ..services import activity_log
from ..services.run_lifecycle import resolve_primary_spec

router = APIRouter()


def _stamp_spec(linked_pr: LinkedPullRequest, issue: Issue, db: Session) -> None:
    """Stamp the PR with the issue's primary spec doc + current revision (atlas #180),
    but only when not already set — a re-link keeps the revision the work targeted.
    Best-effort: an issue with no linked spec leaves both columns NULL."""
    if linked_pr.spec_revision_id is not None or linked_pr.spec_document_id is not None:
        return
    doc_id, revision_id = resolve_primary_spec(db, issue)
    linked_pr.spec_document_id = doc_id
    linked_pr.spec_revision_id = revision_id


def _serialize_pr(pr: LinkedPullRequest, db: Session) -> LinkedPRResponse:
    """LinkedPRResponse enriched with the derived spec fields: the revision number and
    whether the PR's spec revision is stale (the doc has advanced past it)."""
    resp = LinkedPRResponse.model_validate(pr)
    if pr.spec_revision_id is not None:
        rev = (
            db.query(DocumentRevision.revision_number)
            .filter(DocumentRevision.id == pr.spec_revision_id)
            .first()
        )
        resp.spec_revision_number = rev[0] if rev else None
        if pr.spec_document_id is not None:
            cur = (
                db.query(Document.current_revision_id)
                .filter(Document.id == pr.spec_document_id)
                .first()
            )
            if cur is not None and cur[0] is not None:
                resp.spec_is_stale = cur[0] != pr.spec_revision_id
    return resp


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

    return [_serialize_pr(pr, db) for pr in linked_prs]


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
        # Backfill the spec provenance if it was never stamped (e.g. linked before #180,
        # or the spec was linked to the issue after the first PR link). Never overwrites.
        _stamp_spec(existing, issue, db)
        _snapshot_inputs(db, issue, current_user, existing)
        db.commit()
        db.refresh(existing)
        response.status_code = status.HTTP_200_OK
        return _serialize_pr(existing, db)

    fields = pr_data.dict()
    fields["issue_id"] = issue.id
    linked_pr = LinkedPullRequest(
        **fields,
        repository_id=repository.id,
    )
    # Stamp which spec + revision this PR was built against (atlas #180).
    _stamp_spec(linked_pr, issue, db)
    db.add(linked_pr)
    # Surface the link on the issue's activity trail (like artifacts / section / AC
    # changes) so it shows up in the timeline, not only the standalone linked-PRs list.
    activity_log.record_event(
        db, "pr_linked", issue=issue, repository_id=repository.id,
        actor=current_user.username, actor_id=current_user.id,
        new_value=linked_pr.github_pr_url,
        comment=f"PR #{linked_pr.github_pr_number} ({linked_pr.state}) linked",
    )
    _snapshot_inputs(db, issue, current_user, linked_pr)
    db.commit()
    db.refresh(linked_pr)

    return _serialize_pr(linked_pr, db)


def _snapshot_inputs(db: Session, issue, user, pr) -> None:
    """Record which file versions + spec revisions this PR was built from (agents; part I)."""
    from ..services import issue_files
    issue_files.snapshot(db, issue, user, kind="pr", ref=str(pr.github_pr_number), url=pr.github_pr_url)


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
