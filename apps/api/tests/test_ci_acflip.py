"""Tests for automated acceptance-criterion auto-flip (c6g.5, plan §5)."""

import pytest

from app.models.document import ACStatus
from app.models.ci import compute_test_identifier
from app.schemas.ci import CITestReport
from app.services.ci_acflip import apply_ac_autoflip


def _test(file_path, test_name, status, class_name=None, params=None):
    return CITestReport(
        file_path=file_path, class_name=class_name, test_name=test_name,
        params=params, status=status,
    )


@pytest.fixture()
def issue_with_ac(db, repo, owner, make_issue, make_spec_doc, make_section, make_ac, link_issue_doc):
    """An issue with a linked spec doc + section + one AC (verification_method unset)."""
    issue = make_issue()
    doc = make_spec_doc()
    section = make_section(doc)
    link_issue_doc(issue, doc)
    ac = make_ac(section)
    return {"issue": issue, "ac": ac}


def test_automated_ac_flips_to_met_on_pass(db, issue_with_ac):
    ac = issue_with_ac["ac"]
    ac.verification_method = "automated:tests/test_a.py::TestA::test_ok"
    db.flush()
    flipped = apply_ac_autoflip(
        db, issue_with_ac["issue"],
        [_test("tests/test_a.py", "test_ok", "passed", class_name="TestA")],
        github_run_url="http://run/42",
    )
    db.flush()
    assert str(ac.id) in flipped
    assert ac.status == ACStatus.met
    assert ac.evidence == "http://run/42"


def test_automated_ac_flips_to_not_met_on_fail(db, issue_with_ac):
    ac = issue_with_ac["ac"]
    ac.status = ACStatus.met
    ac.verification_method = "automated:tests/test_a.py::TestA::test_ok"
    db.flush()
    apply_ac_autoflip(
        db, issue_with_ac["issue"],
        [_test("tests/test_a.py", "test_ok", "failed", class_name="TestA")],
        github_run_url="http://run/43",
    )
    db.flush()
    assert ac.status == ACStatus.not_met
    assert ac.evidence is None


def test_manual_ac_is_untouched(db, issue_with_ac):
    ac = issue_with_ac["ac"]
    ac.verification_method = "manual"
    db.flush()
    flipped = apply_ac_autoflip(
        db, issue_with_ac["issue"],
        [_test("tests/test_a.py", "test_ok", "passed", class_name="TestA")],
        github_run_url="http://run/44",
    )
    assert flipped == []
    assert ac.status == ACStatus.not_met


def test_waived_ac_not_overridden(db, issue_with_ac):
    ac = issue_with_ac["ac"]
    ac.status = ACStatus.waived
    ac.evidence = "human waiver"
    ac.verification_method = "automated:tests/test_a.py::TestA::test_ok"
    db.flush()
    flipped = apply_ac_autoflip(
        db, issue_with_ac["issue"],
        [_test("tests/test_a.py", "test_ok", "failed", class_name="TestA")],
        github_run_url="http://run/45",
    )
    assert flipped == []
    assert ac.status == ACStatus.waived
    assert ac.evidence == "human waiver"


def test_match_by_sha_identifier(db, issue_with_ac):
    ac = issue_with_ac["ac"]
    ident = compute_test_identifier("tests/test_a.py", "TestA", "test_ok", None)
    ac.verification_method = f"automated:{ident}"
    db.flush()
    apply_ac_autoflip(
        db, issue_with_ac["issue"],
        [_test("tests/test_a.py", "test_ok", "passed", class_name="TestA")],
        github_run_url="http://run/46",
    )
    db.flush()
    assert ac.status == ACStatus.met


def test_unexercised_test_leaves_ac_alone(db, issue_with_ac):
    ac = issue_with_ac["ac"]
    ac.verification_method = "automated:tests/test_other.py::test_nope"
    db.flush()
    flipped = apply_ac_autoflip(
        db, issue_with_ac["issue"],
        [_test("tests/test_a.py", "test_ok", "passed", class_name="TestA")],
        github_run_url="http://run/47",
    )
    assert flipped == []
    assert ac.status == ACStatus.not_met
