"""Tests for the requirements-coverage engine (spec → test → merged).

Exercises each of the five buckets, the waived exclusion, precedence
(failing > enforced), the headline pct_enforced, and the release rollup.
"""

import pytest

from app.models.document import ACStatus
from app.models.ci import CIRun, TestCase, TestResult, compute_test_identifier
from app.models.test_case_spec import TestCaseSpec
from app.models.linked_pr import LinkedPullRequest
from app.services import requirements_coverage as rc


# ── builders ─────────────────────────────────────────────────────────────────


def _make_test_result(db, repo, file_path, test_name, status, *, class_name=None,
                      params=None, run_url="http://run/1"):
    """A TestCase + one TestResult (via a CIRun) with the given latest status."""
    ident = compute_test_identifier(file_path, class_name, test_name, params)
    tc = TestCase(repository_id=repo.id, file_path=file_path, class_name=class_name,
                  test_name=test_name, params=params, identifier=ident)
    db.add(tc)
    db.flush()
    run = CIRun(repository_id=repo.id, scope="issue", stage="UNIT_TEST",
                status="passed" if status == "passed" else "failed", github_run_url=run_url)
    db.add(run)
    db.flush()
    db.add(TestResult(ci_run_id=run.id, test_case_id=tc.id, status=status))
    db.flush()
    return ident


def _make_spec(db, repo, doc, ac, *, identifier=None, spec_status="confirmed"):
    spec = TestCaseSpec(
        document_id=doc.id, repository_id=repo.id, acceptance_criterion_id=ac.id,
        title="check " + (ac.ref or "AC"), bound_test_identifier=identifier,
        status=spec_status,
    )
    db.add(spec)
    db.flush()
    return spec


def _merge_issue(db, repo, issue):
    db.add(LinkedPullRequest(issue_id=issue.id, repository_id=repo.id, github_pr_number=1,
                             github_pr_url="http://pr/1", title="pr", state="merged"))
    db.flush()


def _bucket_of(db, repo, doc, ac_id):
    cov = rc.compute_document_coverage(db, repo.id, doc)
    for section in cov["sections"]:
        for crit in section["criteria"]:
            if crit["ac_id"] == str(ac_id):
                return crit
    raise AssertionError(f"AC {ac_id} not found in coverage map")


# ── per-bucket ─────────────────────────────────────────────────────────────────


def test_no_test_bucket(db, repo, make_spec_doc, make_section, make_ac):
    doc = make_spec_doc()
    ac = make_ac(make_section(doc))
    crit = _bucket_of(db, repo, doc, ac.id)
    assert crit["bucket"] == rc.BUCKET_NO_TEST


def test_enforced_bucket(db, repo, make_issue, make_spec_doc, make_section, make_ac, link_issue_doc):
    issue = make_issue()
    doc = make_spec_doc()
    section = make_section(doc)
    section.linked_issue_id = issue.id
    link_issue_doc(issue, doc)
    ac = make_ac(section)
    ident = _make_test_result(db, repo, "tests/test_a.py", "test_ok", "passed", class_name="TestA")
    _make_spec(db, repo, doc, ac, identifier=ident, spec_status="confirmed")
    _merge_issue(db, repo, issue)

    crit = _bucket_of(db, repo, doc, ac.id)
    assert crit["bucket"] == rc.BUCKET_ENFORCED
    assert crit["merged"] is True
    assert crit["test"]["last_result"] == "passed"


def test_passing_unmerged_bucket(db, repo, make_issue, make_spec_doc, make_section, make_ac, link_issue_doc):
    issue = make_issue()
    doc = make_spec_doc()
    section = make_section(doc)
    section.linked_issue_id = issue.id
    link_issue_doc(issue, doc)
    ac = make_ac(section)
    ident = _make_test_result(db, repo, "tests/test_b.py", "test_ok", "passed")
    _make_spec(db, repo, doc, ac, identifier=ident, spec_status="confirmed")
    # no merged PR

    crit = _bucket_of(db, repo, doc, ac.id)
    assert crit["bucket"] == rc.BUCKET_PASSING_UNMERGED
    assert crit["merged"] is False


def test_failing_bucket(db, repo, make_spec_doc, make_section, make_ac):
    doc = make_spec_doc()
    ac = make_ac(make_section(doc))
    ident = _make_test_result(db, repo, "tests/test_c.py", "test_bad", "failed")
    _make_spec(db, repo, doc, ac, identifier=ident, spec_status="confirmed")

    crit = _bucket_of(db, repo, doc, ac.id)
    assert crit["bucket"] == rc.BUCKET_FAILING


def test_vacuous_when_spec_only_proposed(db, repo, make_spec_doc, make_section, make_ac):
    """A passing test bound to a NOT-yet-confirmed spec has no teeth → vacuous."""
    doc = make_spec_doc()
    ac = make_ac(make_section(doc))
    ident = _make_test_result(db, repo, "tests/test_d.py", "test_ok", "passed")
    _make_spec(db, repo, doc, ac, identifier=ident, spec_status="proposed")

    crit = _bucket_of(db, repo, doc, ac.id)
    assert crit["bucket"] == rc.BUCKET_VACUOUS
    assert any("proposed" in r for r in crit["reasons"])


def test_vacuous_when_met_by_hand(db, repo, make_spec_doc, make_section, make_ac):
    """AC marked met with manual evidence and no automated test → vacuous, not enforced."""
    doc = make_spec_doc()
    ac = make_ac(make_section(doc), status=ACStatus.met, evidence="looked at it")
    crit = _bucket_of(db, repo, doc, ac.id)
    assert crit["bucket"] == rc.BUCKET_VACUOUS
    assert any("manual" in r for r in crit["reasons"])


def test_waived_excluded_from_denominator(db, repo, make_spec_doc, make_section, make_ac):
    doc = make_spec_doc()
    ac = make_ac(make_section(doc), status=ACStatus.waived, evidence="human waiver")
    cov = rc.compute_document_coverage(db, repo.id, doc)
    assert cov["summary"]["waived"] == 1
    assert cov["summary"]["total"] == 1
    # denominator is total - waived = 0 → pct undefined, not a divide-by-zero.
    assert cov["summary"]["pct_enforced"] is None


def test_failing_beats_enforced_precedence(db, repo, make_issue, make_spec_doc, make_section, make_ac, link_issue_doc):
    """A clause with one passing (merged) and one failing teeth test is FAILING."""
    issue = make_issue()
    doc = make_spec_doc()
    section = make_section(doc)
    section.linked_issue_id = issue.id
    link_issue_doc(issue, doc)
    ac = make_ac(section)
    good = _make_test_result(db, repo, "tests/test_e.py", "test_ok", "passed")
    bad = _make_test_result(db, repo, "tests/test_e.py", "test_bad", "failed")
    _make_spec(db, repo, doc, ac, identifier=good, spec_status="confirmed")
    _make_spec(db, repo, doc, ac, identifier=bad, spec_status="confirmed")
    _merge_issue(db, repo, issue)

    crit = _bucket_of(db, repo, doc, ac.id)
    assert crit["bucket"] == rc.BUCKET_FAILING


def test_automated_verification_method_counts_as_teeth(db, repo, make_issue, make_spec_doc, make_section, make_ac, link_issue_doc):
    """An automated verification_method (no TestCaseSpec) is human-ratified → teeth."""
    issue = make_issue()
    doc = make_spec_doc()
    section = make_section(doc)
    section.linked_issue_id = issue.id
    link_issue_doc(issue, doc)
    ac = make_ac(section)
    _make_test_result(db, repo, "tests/test_f.py", "test_ok", "passed", class_name="TestF")
    ac.verification_method = "automated:tests/test_f.py::TestF::test_ok"
    db.flush()
    _merge_issue(db, repo, issue)

    crit = _bucket_of(db, repo, doc, ac.id)
    assert crit["bucket"] == rc.BUCKET_ENFORCED


def test_pct_enforced_headline(db, repo, make_issue, make_spec_doc, make_section, make_ac, link_issue_doc):
    """1 enforced + 1 no_test + 1 waived → denom 2, pct 50."""
    issue = make_issue()
    doc = make_spec_doc()
    section = make_section(doc)
    section.linked_issue_id = issue.id
    link_issue_doc(issue, doc)

    enforced = make_ac(section)
    ident = _make_test_result(db, repo, "tests/test_g.py", "test_ok", "passed")
    _make_spec(db, repo, doc, enforced, identifier=ident, spec_status="confirmed")
    _merge_issue(db, repo, issue)

    make_ac(section)                                   # no_test
    make_ac(section, status=ACStatus.waived, evidence="waived")

    cov = rc.compute_document_coverage(db, repo.id, doc)
    s = cov["summary"]
    assert s["total"] == 3 and s["waived"] == 1 and s["enforced"] == 1
    assert s["pct_enforced"] == 50


def test_aggregate_summaries_rollup():
    a = {"total": 2, "waived": 0, "enforced": 2, "passing_unmerged": 0, "failing": 0, "vacuous": 0, "no_test": 0}
    b = {"total": 3, "waived": 1, "enforced": 0, "passing_unmerged": 0, "failing": 1, "vacuous": 0, "no_test": 1}
    agg = rc.aggregate_summaries([a, b])
    assert agg["total"] == 5 and agg["enforced"] == 2 and agg["waived"] == 1
    # denom = 5 - 1 = 4, enforced 2 → 50%
    assert agg["pct_enforced"] == 50
