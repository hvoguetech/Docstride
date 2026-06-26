"""CI gate evaluation — issue-scope and release-scope (c6g.6, plan §7).

Pure pass/fail computation against a repo's ``required_ci_stages``, independent of
the annotate-vs-block posture (callers apply mode).

Issue scope is **head-pinned**: a required stage passes iff the latest CIRun for
that stage *on the issue's head commit* has ``status == 'passed'``. The head commit
is the commit of the most recent issue-scoped run (i.e. the newest commit CI has
touched for this issue). Without this pin the gate would accept a stage that passed
on an OLD commit even when newer commits never re-ran it (common with path-filtered
one-job-per-stage workflows) — a stale cross-commit pass that masks an unverified
HEAD. A required stage with no passing run on the head commit fails closed.

Release scope has no single head commit, so its release-scoped check stays
"latest run per stage"; the member-issue rollup inherits the head-pin via
``evaluate_issue_ci``.
"""

from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from ..models.ci import CIRun, resolve_required_ci_stages
from ..models.issue import Issue
from ..models.release import Release


def _latest_stage_passed(db: Session, *, stage: str, scope: str,
                         issue_id=None, release_id=None,
                         commit_sha: Optional[str] = None) -> bool:
    q = db.query(CIRun).filter(CIRun.scope == scope, CIRun.stage == stage)
    if issue_id is not None:
        q = q.filter(CIRun.issue_id == issue_id)
    if release_id is not None:
        q = q.filter(CIRun.release_id == release_id)
    if commit_sha is not None:
        q = q.filter(CIRun.commit_sha == commit_sha)
    latest = q.order_by(CIRun.created_at.desc()).first()
    return latest is not None and latest.status == "passed"


def _issue_head_sha(db: Session, issue_id) -> Optional[str]:
    """Commit of the most recent issue-scoped CIRun — the commit the gate pins to.

    None when no issue-scoped run exists (⇒ no CI evidence ⇒ every required stage
    fails closed downstream).
    """
    latest = (
        db.query(CIRun)
        .filter(CIRun.scope == "issue", CIRun.issue_id == issue_id)
        .order_by(CIRun.created_at.desc())
        .first()
    )
    return latest.commit_sha if latest else None


def evaluate_issue_ci(db: Session, issue: Issue,
                      head_sha: Optional[str] = None) -> dict:
    """{passed, required, failing, head_sha} for the issue's head commit.

    Each required stage must have a *passing* run on ``head_sha`` (the issue's head
    commit; derived from the latest issue-scoped run when not supplied by the
    caller). A stage with no passing run on that commit is failing — including
    stages that passed only on an earlier commit, or never reported.

    Empty required_ci_stages ⇒ nothing gates ⇒ passed.
    """
    repo = issue.repository
    required = resolve_required_ci_stages(repo) if repo else []
    head = head_sha if head_sha is not None else _issue_head_sha(db, issue.id)
    failing = [
        stage for stage in required
        if not _latest_stage_passed(
            db, stage=stage, scope="issue", issue_id=issue.id, commit_sha=head
        )
    ]
    return {"passed": not failing, "required": required,
            "failing": failing, "head_sha": head}


def evaluate_release_ci(db: Session, release: Release) -> dict:
    """Both-rollup release gate (plan §7.2):

    (a) the latest release-scoped run passed for every required stage, AND
    (b) every issue with release_id == this release has its issue-scoped CI passing.
    """
    repo = release.repository
    required = resolve_required_ci_stages(repo) if repo else []

    # (a) release-scoped required stages
    release_failing = [
        stage for stage in required
        if not _latest_stage_passed(db, stage=stage, scope="release", release_id=release.id)
    ]

    # (b) every member issue's own issue-scoped CI
    member_issues = db.query(Issue).filter(Issue.release_id == release.id).all()
    failing_issues = [
        {"number": iss.number, "failing": ev["failing"]}
        for iss in member_issues
        if not (ev := evaluate_issue_ci(db, iss))["passed"]
    ]

    passed = not release_failing and not failing_issues
    return {
        "passed": passed,
        "required": required,
        "release_failing_stages": release_failing,
        "failing_issues": failing_issues,
    }
