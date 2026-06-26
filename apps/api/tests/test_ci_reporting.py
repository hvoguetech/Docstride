"""Tests for the flakiness rollup + failure-history reporting (c6g.4, plan §4.4/§8.1)."""

from datetime import datetime, timezone, timedelta

import pytest
from sqlalchemy import text

from app.models.ci import CIRun, TestCase as TestCaseModel, TestResult as TestResultModel
# Imported as a module so pytest does not collect the test_* helper functions.
from app.services import ci_reporting


@pytest.fixture()
def seeded(db, repo, owner):
    """Two test cases across several runs:

    case A: passed then failed on the SAME commit  -> same_commit_flaky, fail_rate 0.5
    case B: passed twice on different commits       -> not flaky, fail_rate 0.0
    Plus one release-scoped failing run of case A for scope-filter tests.
    """
    from app.models.issue import Issue
    issue = Issue(repository_id=repo.id, number=300, title="t", author_id=owner.id)
    db.add(issue)
    db.flush()

    case_a = TestCaseModel(repository_id=repo.id, file_path="t/a.py", test_name="test_a",
                           identifier="a" * 64)
    case_b = TestCaseModel(repository_id=repo.id, file_path="t/b.py", test_name="test_b",
                           identifier="b" * 64)
    db.add_all([case_a, case_b])
    db.flush()

    def run(stage, status, commit, scope="issue", issue_id=None, release_id=None):
        r = CIRun(repository_id=repo.id, scope=scope, stage=stage, status=status,
                  commit_sha=commit, issue_id=issue_id, release_id=release_id)
        db.add(r)
        db.flush()
        return r

    # issue-scoped runs
    r1 = run("UNIT_TEST", "passed", "c1", issue_id=issue.id)
    r2 = run("UNIT_TEST", "failed", "c1", issue_id=issue.id)  # same commit as r1 -> flaky for A
    r3 = run("UNIT_TEST", "passed", "c2", issue_id=issue.id)
    # Explicit, distinct timestamps so newest-first ordering is deterministic.
    t0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
    db.add_all([
        TestResultModel(ci_run_id=r1.id, test_case_id=case_a.id, status="passed", created_at=t0),
        TestResultModel(ci_run_id=r2.id, test_case_id=case_a.id, status="failed",
                        created_at=t0 + timedelta(minutes=1)),
        TestResultModel(ci_run_id=r1.id, test_case_id=case_b.id, status="passed", created_at=t0),
        TestResultModel(ci_run_id=r3.id, test_case_id=case_b.id, status="passed",
                        created_at=t0 + timedelta(minutes=2)),
    ])
    db.flush()
    return {"repo": repo, "issue": issue, "case_a": case_a, "case_b": case_b}


def _by_id(rows, tc_id):
    return next(r for r in rows if str(r["test_case_id"]) == str(tc_id))


def test_rollup_counts_and_flaky_flag(db, seeded):
    rows = ci_reporting.test_case_stats(db, seeded["repo"])
    assert len(rows) == 2
    a = _by_id(rows, seeded["case_a"].id)
    assert a["run_count"] == 2
    assert a["fail_count"] == 1
    assert a["fail_rate"] == 0.5
    assert a["same_commit_flaky"] is True
    b = _by_id(rows, seeded["case_b"].id)
    assert b["fail_count"] == 0
    assert b["same_commit_flaky"] is False


def test_flaky_only_filter(db, seeded):
    rows = ci_reporting.test_case_stats(db, seeded["repo"], flaky_only=True)
    assert len(rows) == 1
    assert str(rows[0]["test_case_id"]) == str(seeded["case_a"].id)


def test_scope_issue_filter(db, seeded):
    rows = ci_reporting.test_case_stats(db, seeded["repo"], scope="issue", issue_number=300)
    # both cases ran in the issue scope
    assert {str(r["test_case_id"]) for r in rows} == {
        str(seeded["case_a"].id), str(seeded["case_b"].id)
    }


def test_history_newest_first(db, seeded):
    hist = ci_reporting.test_case_history(db, seeded["repo"], str(seeded["case_a"].id))
    assert [h["status"] for h in hist] == ["failed", "passed"]  # r2 then r1
    assert all(h["stage"] == "UNIT_TEST" for h in hist)


def test_stats_view_is_queryable(db, seeded):
    rows = db.execute(
        text("SELECT test_case_id, run_count, fail_count, same_commit_flaky "
             "FROM test_case_stats WHERE repository_id = :rid"),
        {"rid": str(seeded["repo"].id)},
    ).mappings().all()
    assert len(rows) == 2
    a = _by_id(rows, seeded["case_a"].id)
    assert a["same_commit_flaky"] is True
