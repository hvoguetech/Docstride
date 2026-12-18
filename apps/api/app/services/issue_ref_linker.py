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
from ..models.user import User
from ..models.linked_commit import LinkedCommit
from ..models.linked_pr import LinkedPullRequest
from ..models.repository_github_link import RepositoryGitHubLink
from . import activity_log
from .issue_ref_parser import Ref, QUALIFIED, BEAD, BARE, KEY, parse_references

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


def _projects_bound_to_source(db: Session, workspace_id, source_owner, source_repo) -> list[Repository]:
    """Platform projects IN this workspace bound to the source GitHub repo (owner/name),
    via EITHER the legacy 1:1 column OR a repository_github_links row (a project may relate
    to many repos — Phase 3). Bare ``#N`` only resolves when this is exactly one project."""
    if not (workspace_id and source_owner and source_repo):
        return []
    by_column = (
        db.query(Repository)
        .filter(Repository.workspace_id == workspace_id,
                Repository.github_owner == source_owner,
                Repository.github_repo == source_repo)
        .all()
    )
    by_link = (
        db.query(Repository)
        .join(RepositoryGitHubLink, RepositoryGitHubLink.repository_id == Repository.id)
        .filter(Repository.workspace_id == workspace_id,
                RepositoryGitHubLink.github_owner == source_owner,
                RepositoryGitHubLink.github_repo == source_repo)
        .all()
    )
    # De-dup (a project could match both the column and a link row).
    return list({r.id: r for r in (by_column + by_link)}.values())


def resolve_refs(
    db: Session,
    refs: list[Ref],
    *,
    workspace_id,
    source_owner: Optional[str] = None,
    source_repo: Optional[str] = None,
) -> list[Issue]:
    """Resolve parsed references to platform issues, scoped to ``workspace_id`` (the
    installation's workspace). Repo-agnostic (docs/issue-linking-plan.md §4):

      - QUALIFIED ``owner/project#N`` → the project by owner-username + project-name,
        then issue N — but ONLY if that project is in ``workspace_id`` (authorization).
      - BEAD ``bd:<id>`` → the issue whose ``external_ref`` == id, within the workspace.
      - BARE ``#N`` → resolved only when the SOURCE GitHub repo maps to exactly one
        project in the workspace (else ambiguous → dropped).

    Returns de-duplicated issues. Never raises on a miss — unresolvable refs are skipped.
    The authorization boundary is the workspace: a ref can only resolve to an issue whose
    project belongs to the installation's workspace, so a commit in one tenant's repo can
    never link into another tenant's issues."""
    if not workspace_id:
        return []
    found: dict = {}

    def _remember(issue: Optional[Issue]) -> None:
        if issue is not None:
            found[issue.id] = issue

    # Bare #N needs the source repo to map to exactly one project (compute once).
    bound = _projects_bound_to_source(db, workspace_id, source_owner, source_repo)
    bare_project = bound[0] if len(bound) == 1 else None

    for ref in refs:
        if ref.kind == QUALIFIED:
            project = (
                db.query(Repository)
                .join(User, Repository.owner_id == User.id)
                .filter(User.username == ref.owner, Repository.name == ref.project,
                        Repository.workspace_id == workspace_id)  # auth: same workspace
                .first()
            )
            if project is None:
                continue
            _remember(db.query(Issue).filter(Issue.repository_id == project.id,
                                             Issue.number == ref.number).first())
        elif ref.kind == BEAD:
            _remember(
                db.query(Issue)
                .join(Repository, Issue.repository_id == Repository.id)
                .filter(Issue.external_ref == ref.bead_id,
                        Repository.workspace_id == workspace_id)  # auth: same workspace
                .first()
            )
        elif ref.kind == KEY:
            # DP-9: the project with that identifier (or old alias) in this workspace, then issue 9.
            from .repo_identifier import find_repositories
            for project in find_repositories(db, ref.project, workspace_id=workspace_id):
                _remember(db.query(Issue).filter(Issue.repository_id == project.id,
                                                 Issue.number == ref.number).first())
        elif ref.kind == BARE:
            if bare_project is not None:
                _remember(db.query(Issue).filter(Issue.repository_id == bare_project.id,
                                                 Issue.number == ref.number).first())

    return list(found.values())


def resolve_from_text(
    db: Session,
    *texts: Optional[str],
    workspace_id,
    source_owner: Optional[str] = None,
    source_repo: Optional[str] = None,
) -> list[Issue]:
    """Parse references out of the given texts and resolve them (convenience wrapper)."""
    return resolve_refs(db, parse_references(*texts), workspace_id=workspace_id,
                        source_owner=source_owner, source_repo=source_repo)


def link_commit_to_issues(
    db: Session,
    issues: list[Issue],
    *,
    commit_sha: str,
    message: Optional[str] = None,
    author: Optional[str] = None,
    commit_url: Optional[str] = None,
    branch: Optional[str] = None,
    committed_at=None,
    pr_number: Optional[int] = None,
) -> int:
    """Link a commit to a set of ALREADY-RESOLVED issues (repo-agnostic; the issues may
    live in different repositories than the commit's source repo). Each link is keyed to
    the ISSUE's repository. Idempotent per (issue, commit_sha). Returns new links; does
    NOT commit."""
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
        db.add(LinkedCommit(
            issue_id=issue.id, repository_id=issue.repository_id, commit_sha=commit_sha,
            message=message, author=author, commit_url=commit_url, branch=branch,
            pr_number=pr_number, committed_at=committed_at,
        ))
        activity_log.record_event(
            db, "commit_linked", issue=issue, repository_id=issue.repository_id,
            actor=author or "github", actor_id=None, new_value=commit_sha,
            comment=f"commit {commit_sha[:8]} linked (from push)",
        )
        created += 1
    return created


def link_pr_to_issues(
    db: Session,
    issues: list[Issue],
    *,
    github_pr_number: int,
    github_pr_url: str,
    title: str,
    state: str = "open",
    author: Optional[str] = None,
    branch: Optional[str] = None,
    merged_at=None,
) -> int:
    """Link a PR to a set of ALREADY-RESOLVED issues (repo-agnostic). Each link is keyed to
    the ISSUE's repository. Idempotent per (issue, github_pr_number). Returns new links;
    does NOT commit."""
    created = 0
    for issue in issues:
        existing = (
            db.query(LinkedPullRequest)
            .filter(LinkedPullRequest.issue_id == issue.id,
                    LinkedPullRequest.github_pr_number == github_pr_number)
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
        db.add(LinkedPullRequest(
            issue_id=issue.id, repository_id=issue.repository_id,
            github_pr_number=github_pr_number, github_pr_url=github_pr_url, title=title,
            state=state, author=author, branch=branch, merged_at=merged_at,
        ))
        activity_log.record_event(
            db, "pr_linked", issue=issue, repository_id=issue.repository_id,
            actor=author or "github", actor_id=None, new_value=github_pr_url,
            comment=f"PR #{github_pr_number} ({state}) linked (from webhook)",
        )
        created += 1
    return created


