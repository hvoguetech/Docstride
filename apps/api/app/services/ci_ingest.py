"""CI run ingest — idempotent upsert of pipeline results (plan §6).

One inbound POST carries a job with several stages plus the job's executed tests.
Each stage becomes one :class:`CIRun` row (keyed ``(github_run_id, job, stage)``)
so the gate can later ask "did every required stage pass". Executed tests attach
to a single representative *test stage* run for the job; re-POSTing the same job
re-upserts the stage rows and replaces that run's test results in place, so the
whole operation is idempotent at the ``(github_run_id, job)`` granularity.
"""

from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from ..models.repository import Repository
from ..models.issue import Issue
from ..models.release import Release
from ..models.linked_pr import LinkedPullRequest
from ..models.ci import CIRun, TestCase, TestResult, compute_test_identifier
from ..schemas.ci import CIRunIngest
from .ci_acflip import apply_ac_autoflip

_STACK_TRACE_MAX = 10_000  # truncate to keep Postgres lean (plan §4.3)
# Stages whose run a job's executed tests belong to (in preference order).
_TEST_STAGES = ("UNIT_TEST", "INTEGRATION_TEST", "E2E_TEST")


class CIIngestError(ValueError):
    """Raised when the payload cannot be reconciled (bad scope target, etc.)."""


def _resolve_targets(
    db: Session, repository: Repository, payload: CIRunIngest
) -> tuple[Optional[Issue], Optional[Release]]:
    """Resolve the issue or release the run is scoped to."""
    if payload.scope == "issue":
        if payload.issue_number is None:
            raise CIIngestError("scope=issue requires issue_number")
        issue = (
            db.query(Issue)
            .filter(Issue.repository_id == repository.id, Issue.number == payload.issue_number)
            .first()
        )
        if not issue:
            raise CIIngestError(f"issue #{payload.issue_number} not found in this repository")
        return issue, None

    # scope == "release"
    if not payload.release_name:
        raise CIIngestError("scope=release requires release_name")
    release = (
        db.query(Release)
        .filter(Release.repository_id == repository.id, Release.name == payload.release_name)
        .first()
    )
    if not release:
        raise CIIngestError(f"release {payload.release_name!r} not found in this repository")
    return None, release


def _aggregate_status(stage_statuses: list[str]) -> str:
    """Collapse a job's per-stage statuses into a single PR ci_status label."""
    if any(s in ("failed", "error") for s in stage_statuses):
        return "failed"
    if all(s == "passed" for s in stage_statuses):
        return "passed"
    return "running"


def ingest_ci_run(db: Session, repository: Repository, payload: CIRunIngest) -> dict:
    """Upsert a CI run (per stage) + its test results. Returns a summary dict.

    Idempotent on ``(github_run_id, job)``: re-POSTing reuses the stage rows and
    replaces the test-bearing run's results.
    """
    issue, release = _resolve_targets(db, repository, payload)

    run_ids: list[str] = []
    replay = False

    # 1) Upsert one CIRun per stage.
    stage_runs: dict[str, CIRun] = {}
    for stage in payload.stages:
        run = None
        # Only dedupe when we have the GitHub coordinates the unique key needs.
        if payload.github_run_id is not None:
            run = (
                db.query(CIRun)
                .filter(
                    CIRun.github_run_id == payload.github_run_id,
                    CIRun.job == payload.job,
                    CIRun.stage == stage.name,
                )
                .first()
            )
        if run is None:
            run = CIRun(repository_id=repository.id, stage=stage.name)
            db.add(run)
        else:
            replay = True

        run.scope = payload.scope
        run.issue_id = issue.id if issue else None
        run.release_id = release.id if release else None
        run.commit_sha = payload.commit_sha
        run.branch = payload.branch
        run.pr_number = payload.pr_number
        run.github_run_id = payload.github_run_id
        run.github_run_url = payload.github_run_url
        run.workflow = payload.workflow
        run.job = payload.job
        run.status = stage.status
        run.external_ref = payload.external_ref

        db.flush()  # assign run.id
        stage_runs[stage.name] = run
        run_ids.append(str(run.id))

    # 2) Pick the run that executed tests attach to (first present test stage,
    #    else the first stage). All test results hang off this single run.
    primary_run = next(
        (stage_runs[s] for s in _TEST_STAGES if s in stage_runs),
        stage_runs[payload.stages[0].name],
    )

    # 3) Dedupe test_case rows + (re)write test_results for the primary run.
    test_cases_created = 0
    test_results_recorded = 0
    if payload.tests:
        # Idempotency: clear this run's prior results before re-inserting.
        db.query(TestResult).filter(TestResult.ci_run_id == primary_run.id).delete(
            synchronize_session=False
        )
        for t in payload.tests:
            identifier = compute_test_identifier(t.file_path, t.class_name, t.test_name, t.params)
            case = (
                db.query(TestCase)
                .filter(
                    TestCase.repository_id == repository.id,
                    TestCase.identifier == identifier,
                )
                .first()
            )
            if case is None:
                case = TestCase(
                    repository_id=repository.id,
                    file_path=t.file_path,
                    class_name=t.class_name,
                    test_name=t.test_name,
                    params=t.params,
                    identifier=identifier,
                    first_seen_run_id=primary_run.id,
                )
                db.add(case)
                db.flush()
                test_cases_created += 1

            stack = t.stack_trace
            if stack and len(stack) > _STACK_TRACE_MAX:
                stack = stack[:_STACK_TRACE_MAX]
            db.add(
                TestResult(
                    ci_run_id=primary_run.id,
                    test_case_id=case.id,
                    status=t.status,
                    duration_ms=t.duration_ms,
                    retries=t.retries,
                    failure_type=t.failure_type,
                    failure_message=t.failure_message,
                    stack_trace=stack,
                )
            )
            test_results_recorded += 1

    # 4) Mirror the job's aggregate onto the linked PR's ci_status (plan §6).
    if issue is not None and payload.pr_number is not None:
        pr = (
            db.query(LinkedPullRequest)
            .filter(
                LinkedPullRequest.issue_id == issue.id,
                LinkedPullRequest.github_pr_number == payload.pr_number,
            )
            .first()
        )
        if pr is not None:
            pr.ci_status = _aggregate_status([s.status for s in payload.stages])

    # 5) Auto-flip automated acceptance criteria from the executed tests (c6g.5).
    #    Issue-scoped only (plan §5); fires solely on real CI results.
    ac_flipped: list[str] = []
    if issue is not None and payload.tests:
        ac_flipped = apply_ac_autoflip(db, issue, payload.tests, payload.github_run_url)

    db.commit()

    return {
        "repository": payload.repository,
        "scope": payload.scope,
        "run_ids": run_ids,
        "stages_ingested": len(payload.stages),
        "test_cases_created": test_cases_created,
        "test_results_recorded": test_results_recorded,
        "ac_flipped": ac_flipped,
        "idempotent_replay": replay,
    }
