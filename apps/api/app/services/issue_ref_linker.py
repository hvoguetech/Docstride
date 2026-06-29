"""Auto-link git commits and pull requests to issues from their text.

Parses ``#N`` issue references out of commit messages and PR titles/bodies, and
idempotently creates the corresponding LinkedCommit / LinkedPullRequest rows (plus
the matching activity-trail event) for any referenced issue number that actually
exists in the repository.

Deliberately link-only: we never auto-close or transition issues from a "fixes #N"
keyword. Accountability for releasing/closing work sits with humans, so the webhook
only records the link — a human (or an explicit agent action) still moves the issue.
"""

from __future__ import annotations

import re
from typing import Iterable, Optional, Set

from sqlalchemy.orm import Session

from ..models.issue import Issue
from ..models.repository import Repository
from ..models.linked_commit import LinkedCommit
from ..models.linked_pr import LinkedPullRequest
from . import activity_log

# Matches "#123" issue references. We intentionally accept any #N token (not just
# "fixes #N"): GitHub itself links every #N whose number resolves to an issue, and
# we further filter to issue numbers that exist in this repo, which drops noise.
_ISSUE_REF = re.compile(r"#(\d+)")


def extract_issue_refs(*texts: Optional[str]) -> Set[int]:
    """Return the set of distinct issue numbers referenced as ``#N`` across texts."""
    refs: Set[int] = set()
    for text in texts:
        if not text:
            continue
        for m in _ISSUE_REF.finditer(text):
            try:
                refs.add(int(m.group(1)))
            except (ValueError, TypeError):
                continue
    return refs


def _issues_for_refs(db: Session, repository_id, numbers: Iterable[int]) -> list[Issue]:
    nums = list({int(n) for n in numbers})
    if not nums:
        return []
    return (
        db.query(Issue)
        .filter(Issue.repository_id == repository_id, Issue.number.in_(nums))
        .all()
    )


def autolink_commit(
    db: Session,
    repository: Repository,
    *,
    commit_sha: str,
    message: Optional[str] = None,
    author: Optional[str] = None,
    commit_url: Optional[str] = None,
    branch: Optional[str] = None,
    committed_at=None,
    pr_number: Optional[int] = None,
) -> int:
    """Link a commit to every existing issue its message references via ``#N``.

    Idempotent per (issue, commit_sha): a second call refreshes mutable metadata and
    does not duplicate the row or re-emit the event. Returns the number of NEW links
    created (existing links refreshed don't count). Does NOT commit — the caller owns
    the transaction boundary."""
    issues = _issues_for_refs(db, repository.id, extract_issue_refs(message))
    created = 0
    for issue in issues:
        existing = (
            db.query(LinkedCommit)
            .filter(LinkedCommit.issue_id == issue.id, LinkedCommit.commit_sha == commit_sha)
            .first()
        )
        if existing is not None:
            existing.message = message
            existing.author = author
            existing.commit_url = commit_url
            existing.branch = branch
            existing.pr_number = pr_number
            existing.committed_at = committed_at
            continue
        link = LinkedCommit(
            issue_id=issue.id,
            repository_id=repository.id,
            commit_sha=commit_sha,
            message=message,
            author=author,
            commit_url=commit_url,
            branch=branch,
            pr_number=pr_number,
            committed_at=committed_at,
        )
        db.add(link)
        activity_log.record_event(
            db, "commit_linked", issue=issue, repository_id=repository.id,
            actor=author or "github", actor_id=None,
            new_value=commit_sha,
            comment=f"commit {commit_sha[:8]} linked (from push)",
        )
        created += 1
    return created


def autolink_pull_request(
    db: Session,
    repository: Repository,
    *,
    github_pr_number: int,
    github_pr_url: str,
    title: str,
    state: str = "open",
    author: Optional[str] = None,
    branch: Optional[str] = None,
    body: Optional[str] = None,
    merged_at=None,
) -> int:
    """Link a PR to every existing issue its title/body references via ``#N``.

    Idempotent per (issue, github_pr_number): a second call refreshes mutable PR
    metadata (state/title/branch/merge) without duplicating the row or re-emitting the
    event. Returns the number of NEW links created. Does NOT commit."""
    issues = _issues_for_refs(db, repository.id, extract_issue_refs(title, body))
    created = 0
    for issue in issues:
        existing = (
            db.query(LinkedPullRequest)
            .filter(
                LinkedPullRequest.issue_id == issue.id,
                LinkedPullRequest.github_pr_number == github_pr_number,
            )
            .first()
        )
        if existing is not None:
            existing.github_pr_url = github_pr_url
            existing.title = title
            existing.state = state
            existing.author = author
            existing.branch = branch
            if merged_at is not None and existing.merged_at is None:
                existing.merged_at = merged_at
            continue
        link = LinkedPullRequest(
            issue_id=issue.id,
            repository_id=repository.id,
            github_pr_number=github_pr_number,
            github_pr_url=github_pr_url,
            title=title,
            state=state,
            author=author,
            branch=branch,
            merged_at=merged_at,
        )
        db.add(link)
        activity_log.record_event(
            db, "pr_linked", issue=issue, repository_id=repository.id,
            actor=author or "github", actor_id=None,
            new_value=github_pr_url,
            comment=f"PR #{github_pr_number} ({state}) linked (from webhook)",
        )
        created += 1
    return created
