"""Tests for ci_passed (issue) and release_ci_passed (release) gates (c6g.6, plan §7)."""

from datetime import datetime, timezone, timedelta
from itertools import count

import pytest

from app.models.ci import CIRun
from app.services.ci_gate import evaluate_issue_ci, evaluate_release_ci
from app.services.gate_checker import GateChecker

# Monotonic timestamps so "latest run per stage" is deterministic in-transaction
# (server_default now() ties for all rows in one test transaction; real CI POSTs
# arrive at distinct times).
_clock = count()


def _run(db, repo, *, stage, status, scope="issue", issue_id=None, release_id=None, commit="c1"):
    ts = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=next(_clock))
    r = CIRun(repository_id=repo.id, scope=scope, stage=stage, status=status,
              commit_sha=commit, issue_id=issue_id, release_id=release_id, created_at=ts)
    db.add(r)
    db.flush()
    return r


def test_no_required_stages_passes(db, repo, make_issue):
    repo.required_ci_stages = None
    db.flush()
    assert evaluate_issue_ci(db, make_issue())["passed"] is True


def test_issue_ci_fails_when_required_stage_not_passed(db, repo, make_issue):
    repo.required_ci_stages = ["UNIT_TEST", "BUILD"]
    db.flush()
    issue = make_issue()
    _run(db, repo, stage="UNIT_TEST", status="passed", issue_id=issue.id)
    # BUILD never reported -> failing
    res = evaluate_issue_ci(db, issue)
    assert res["passed"] is False
    assert res["failing"] == ["BUILD"]


def test_issue_ci_uses_latest_run_per_stage(db, repo, make_issue):
    repo.required_ci_stages = ["UNIT_TEST"]
    db.flush()
    issue = make_issue()
    _run(db, repo, stage="UNIT_TEST", status="failed", issue_id=issue.id)
    _run(db, repo, stage="UNIT_TEST", status="passed", issue_id=issue.id)  # newer
    assert evaluate_issue_ci(db, issue)["passed"] is True


def test_ci_passed_condition_annotate_vs_block(db, repo, make_issue):
    repo.required_ci_stages = ["UNIT_TEST"]
    db.flush()
    issue = make_issue()
    _run(db, repo, stage="UNIT_TEST", status="failed", issue_id=issue.id)
    checker = GateChecker()

    repo.ci_gate_mode = "annotate"
    db.flush()
    res = checker._check_ci_passed(issue, db)
    assert res["passed"] is True
    assert res["details"]["ci_advisory"] is True
    assert res["details"]["failing_stages"] == ["UNIT_TEST"]

    repo.ci_gate_mode = "block"
    db.flush()
    res = checker._check_ci_passed(issue, db)
    assert res["passed"] is False
    assert "UNIT_TEST" in res["message"]


def test_issue_ci_head_pinned_rejects_stale_cross_commit_pass(db, repo, make_issue):
    """The stale-pass hole: LINT passed on an old commit, then a new commit only
    re-ran UNIT_TEST. Head-pinning must reject — LINT has no pass on HEAD."""
    repo.required_ci_stages = ["UNIT_TEST", "LINT"]
    db.flush()
    issue = make_issue()
    # Commit A: both stages pass.
    _run(db, repo, stage="LINT", status="passed", issue_id=issue.id, commit="A")
    _run(db, repo, stage="UNIT_TEST", status="passed", issue_id=issue.id, commit="A")
    # Commit B: only UNIT_TEST re-runs (LINT path-filtered / skipped).
    _run(db, repo, stage="UNIT_TEST", status="passed", issue_id=issue.id, commit="B")

    res = evaluate_issue_ci(db, issue)
    assert res["head_sha"] == "B"
    assert res["passed"] is False
    assert res["failing"] == ["LINT"]  # stale 'A' pass does not count


def test_issue_ci_passes_when_all_required_stages_pass_on_head(db, repo, make_issue):
    repo.required_ci_stages = ["UNIT_TEST", "LINT"]
    db.flush()
    issue = make_issue()
    _run(db, repo, stage="LINT", status="passed", issue_id=issue.id, commit="A")
    _run(db, repo, stage="UNIT_TEST", status="passed", issue_id=issue.id, commit="A")
    # Commit B re-runs BOTH required stages.
    _run(db, repo, stage="UNIT_TEST", status="passed", issue_id=issue.id, commit="B")
    _run(db, repo, stage="LINT", status="passed", issue_id=issue.id, commit="B")

    res = evaluate_issue_ci(db, issue)
    assert res["head_sha"] == "B"
    assert res["passed"] is True


def test_issue_ci_explicit_head_sha_override(db, repo, make_issue):
    """A caller (e.g. PR-head webhook) can pin to a specific commit."""
    repo.required_ci_stages = ["UNIT_TEST"]
    db.flush()
    issue = make_issue()
    _run(db, repo, stage="UNIT_TEST", status="passed", issue_id=issue.id, commit="A")
    _run(db, repo, stage="UNIT_TEST", status="failed", issue_id=issue.id, commit="B")

    # Latest run is B (failed) -> derived head gates as failing...
    assert evaluate_issue_ci(db, issue)["passed"] is False
    # ...but pinning explicitly to A (which passed) gates as passing.
    res = evaluate_issue_ci(db, issue, head_sha="A")
    assert res["head_sha"] == "A"
    assert res["passed"] is True


def test_release_both_rollup(db, repo, make_issue):
    repo.required_ci_stages = ["UNIT_TEST"]
    db.flush()
    from app.models.release import Release, ReleaseState
    release = Release(repository_id=repo.id, name="v1", state=ReleaseState.IN_PROGRESS)
    db.add(release)
    db.flush()

    issue = make_issue()
    issue.release_id = release.id
    db.flush()

    # release-scoped stage passes, but the member issue's stage fails -> rollup fails (b)
    _run(db, repo, stage="UNIT_TEST", status="passed", scope="release", release_id=release.id)
    _run(db, repo, stage="UNIT_TEST", status="failed", issue_id=issue.id)
    res = evaluate_release_ci(db, release)
    assert res["passed"] is False
    assert res["failing_issues"] and res["failing_issues"][0]["number"] == issue.number

    # fix the member issue -> both rollups pass
    _run(db, repo, stage="UNIT_TEST", status="passed", issue_id=issue.id)
    res2 = evaluate_release_ci(db, release)
    assert res2["passed"] is True
