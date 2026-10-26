"""Requirements coverage — delivery of each spec clause (acceptance criterion).

Buckets: done (met + implementing work merged) | met_unmerged | in_progress (an issue implements
it) | not_started; waived is shown but excluded from the denominator. (Coverage used to bucket by
CI test results; the CI feature was removed.)

DB-backed; skips when the dev Postgres is unreachable (conftest)."""
from __future__ import annotations

from app.models.document import ACStatus
from app.models.linked_pr import LinkedPullRequest
from app.services import requirements_coverage as rc


def _merge_issue(db, repo, issue):
    db.add(LinkedPullRequest(issue_id=issue.id, repository_id=repo.id, github_pr_number=1,
                             github_pr_url="http://pr/1", title="pr", state="merged"))
    db.flush()


def _crit(db, repo, doc, ac_id):
    cov = rc.compute_document_coverage(db, repo.id, doc)
    for section in cov["sections"]:
        for crit in section["criteria"]:
            if crit["ac_id"] == str(ac_id):
                return crit
    raise AssertionError(f"AC {ac_id} not found in coverage map")


def test_not_started_without_an_issue(db, repo, make_spec_doc, make_section, make_ac):
    doc = make_spec_doc()
    ac = make_ac(make_section(doc), status=ACStatus.not_met)
    c = _crit(db, repo, doc, ac.id)
    assert c["bucket"] == "not_started" and c["has_issue"] is False


def test_in_progress_when_an_issue_implements_it(db, repo, make_issue, make_spec_doc, make_section, make_ac, link_issue_doc):
    doc = make_spec_doc()
    ac = make_ac(make_section(doc), status=ACStatus.not_met)
    link_issue_doc(make_issue(), doc)
    assert _crit(db, repo, doc, ac.id)["bucket"] == "in_progress"


def test_met_but_unmerged(db, repo, make_issue, make_spec_doc, make_section, make_ac, link_issue_doc):
    doc = make_spec_doc()
    ac = make_ac(make_section(doc), status=ACStatus.met, evidence="https://pr/1")
    link_issue_doc(make_issue(), doc)
    c = _crit(db, repo, doc, ac.id)
    assert c["bucket"] == "met_unmerged" and c["merged"] is False


def test_done_when_met_and_merged(db, repo, make_issue, make_spec_doc, make_section, make_ac, link_issue_doc):
    doc = make_spec_doc()
    ac = make_ac(make_section(doc), status=ACStatus.met, evidence="https://pr/1")
    issue = make_issue()
    link_issue_doc(issue, doc)
    _merge_issue(db, repo, issue)
    c = _crit(db, repo, doc, ac.id)
    assert c["bucket"] == "done" and c["merged"] is True


def test_ac_linked_issue_takes_precedence(db, repo, make_issue, make_spec_doc, make_section, make_ac, link_issue_doc):
    """An AC's own linked issue decides 'merged', not some other issue on the document."""
    doc = make_spec_doc()
    ac = make_ac(make_section(doc), status=ACStatus.met, evidence="https://pr/1")
    own, other = make_issue(), make_issue()
    link_issue_doc(other, doc)
    _merge_issue(db, repo, other)          # the doc's other issue is merged…
    ac.linked_issue_id = own.id            # …but this clause's own issue is not
    db.flush()
    assert _crit(db, repo, doc, ac.id)["bucket"] == "met_unmerged"


def test_waived_excluded_and_pct_done(db, repo, make_issue, make_spec_doc, make_section, make_ac, link_issue_doc):
    doc = make_spec_doc()
    sec = make_section(doc)
    issue = make_issue()
    link_issue_doc(issue, doc)
    _merge_issue(db, repo, issue)
    make_ac(sec, status=ACStatus.met, evidence="e")       # done
    make_ac(sec, status=ACStatus.not_met)                 # in progress
    make_ac(sec, status=ACStatus.waived, evidence="w")    # excluded
    s = rc.compute_document_coverage(db, repo.id, doc)["summary"]
    assert (s["total"], s["waived"], s["done"], s["in_progress"]) == (3, 1, 1, 1)
    assert s["pct_done"] == 50
    assert rc.pct_done_by_document(db, repo.id, [doc]) == {str(doc.id): 50}


def test_aggregate_summaries_rollup():
    agg = rc.aggregate_summaries([
        {"total": 4, "waived": 0, "done": 2, "met_unmerged": 1, "in_progress": 1, "not_started": 0},
        {"total": 2, "waived": 1, "done": 1, "met_unmerged": 0, "in_progress": 0, "not_started": 0},
    ])
    assert agg["total"] == 6 and agg["done"] == 3 and agg["waived"] == 1
    assert agg["pct_done"] == 60
