"""CI native reporting — flakiness rollup + failure-history queries (c6g.4, plan §4.4/§8.1).

These read straight from ``test_results``/``ci_runs``/``test_cases`` (the source of
truth the gate also reads) and support filtering by scope (issue/release) and a
time window — the scoped counterpart to the all-time ``test_case_stats`` view.
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import text
from sqlalchemy.orm import Session

from ..models.repository import Repository
from ..models.issue import Issue
from ..models.release import Release


class CIReportingError(ValueError):
    """Raised when a scope target cannot be resolved."""


def _resolve_scope_ids(
    db: Session,
    repository: Repository,
    scope: Optional[str],
    issue_number: Optional[int],
    release_name: Optional[str],
) -> tuple[Optional[str], Optional[str]]:
    """Map scope + identifier to (issue_id, release_id) filters."""
    if scope == "issue" and issue_number is not None:
        issue = (
            db.query(Issue)
            .filter(Issue.repository_id == repository.id, Issue.number == issue_number)
            .first()
        )
        if not issue:
            raise CIReportingError(f"issue #{issue_number} not found in this repository")
        return str(issue.id), None
    if scope == "release" and release_name is not None:
        release = (
            db.query(Release)
            .filter(Release.repository_id == repository.id, Release.name == release_name)
            .first()
        )
        if not release:
            raise CIReportingError(f"release {release_name!r} not found in this repository")
        return None, str(release.id)
    return None, None


def test_case_stats(
    db: Session,
    repository: Repository,
    *,
    scope: Optional[str] = None,
    issue_number: Optional[int] = None,
    release_name: Optional[str] = None,
    since: Optional[datetime] = None,
    flaky_only: bool = False,
    limit: int = 100,
) -> list[dict]:
    """Per-test_case rollup: run_count, fail_count, fail_rate, same_commit_flaky.

    Answers "which test failed how many times" with the same-commit flake flag,
    at issue / release / all scope (plan §8.1).
    """
    issue_id, release_id = _resolve_scope_ids(db, repository, scope, issue_number, release_name)

    where = ["cr.repository_id = :repo_id"]
    params: dict = {"repo_id": str(repository.id), "limit": limit}
    if scope in ("issue", "release"):
        where.append("cr.scope = :scope")
        params["scope"] = scope
    if issue_id:
        where.append("cr.issue_id = :issue_id")
        params["issue_id"] = issue_id
    if release_id:
        where.append("cr.release_id = :release_id")
        params["release_id"] = release_id
    if since is not None:
        where.append("tr.created_at >= :since")
        params["since"] = since
    where_sql = " AND ".join(where)

    having_sql = ""
    if flaky_only:
        having_sql = (
            "HAVING EXISTS (SELECT 1 FROM commit_flaky cf "
            "WHERE cf.test_case_id = f.test_case_id)"
        )

    sql = text(
        f"""
        WITH filtered AS (
            SELECT tr.test_case_id, cr.commit_sha, tr.status, tr.ci_run_id, tr.created_at
            FROM test_results tr
            JOIN ci_runs cr ON cr.id = tr.ci_run_id
            WHERE {where_sql}
        ),
        commit_flaky AS (
            SELECT test_case_id
            FROM filtered
            WHERE commit_sha IS NOT NULL
            GROUP BY test_case_id, commit_sha
            HAVING bool_or(status = 'passed') AND bool_or(status IN ('failed', 'error'))
        )
        SELECT f.test_case_id,
               tc.file_path, tc.class_name, tc.test_name, tc.params, tc.identifier,
               COUNT(DISTINCT f.ci_run_id) AS run_count,
               COUNT(*) FILTER (WHERE f.status IN ('failed', 'error')) AS fail_count,
               ROUND(
                   COUNT(*) FILTER (WHERE f.status IN ('failed', 'error'))::numeric
                   / NULLIF(COUNT(DISTINCT f.ci_run_id), 0), 4
               ) AS fail_rate,
               EXISTS (SELECT 1 FROM commit_flaky cf WHERE cf.test_case_id = f.test_case_id)
                   AS same_commit_flaky,
               MAX(f.created_at) AS last_seen_at
        FROM filtered f
        JOIN test_cases tc ON tc.id = f.test_case_id
        GROUP BY f.test_case_id, tc.file_path, tc.class_name, tc.test_name,
                 tc.params, tc.identifier
        {having_sql}
        ORDER BY fail_count DESC, run_count DESC, tc.file_path ASC
        LIMIT :limit
        """
    )
    rows = db.execute(sql, params).mappings().all()
    return [
        {
            "test_case_id": r["test_case_id"],
            "file_path": r["file_path"],
            "class_name": r["class_name"],
            "test_name": r["test_name"],
            "params": r["params"],
            "identifier": r["identifier"],
            "run_count": r["run_count"],
            "fail_count": r["fail_count"],
            "fail_rate": float(r["fail_rate"]) if r["fail_rate"] is not None else 0.0,
            "same_commit_flaky": r["same_commit_flaky"],
            "last_seen_at": r["last_seen_at"],
        }
        for r in rows
    ]


def test_case_history(
    db: Session,
    repository: Repository,
    test_case_id: str,
    *,
    limit: int = 100,
) -> list[dict]:
    """Per-run result history for one test_case (newest first)."""
    sql = text(
        """
        SELECT tr.id AS result_id, tr.status, tr.duration_ms, tr.retries,
               tr.failure_type, tr.failure_message, tr.created_at,
               cr.id AS ci_run_id, cr.stage, cr.commit_sha, cr.scope,
               cr.github_run_url
        FROM test_results tr
        JOIN ci_runs cr ON cr.id = tr.ci_run_id
        WHERE tr.test_case_id = :tc_id AND cr.repository_id = :repo_id
        ORDER BY tr.created_at DESC
        LIMIT :limit
        """
    )
    rows = db.execute(
        sql,
        {"tc_id": test_case_id, "repo_id": str(repository.id), "limit": limit},
    ).mappings().all()
    return [dict(r) for r in rows]
