"""GET/POST …/ac-attribution-suggestions — derive AC→issue attribution from PR evidence
(atlas #361, #1). An AC whose evidence PR maps (via LinkedPullRequest) to a single issue
differing from its current attribution is proposed; applying writes linked_issue_id."""

from app.models.document import SpecSection, AcceptanceCriterion, ACStatus
from app.models.linked_pr import LinkedPullRequest


def _pr(db, repo, issue, number):
    db.add(LinkedPullRequest(
        issue_id=issue.id, repository_id=repo.id, github_pr_number=number,
        github_pr_url=f"https://github.com/o/r/pull/{number}", title="t", state="merged",
    ))
    db.flush()


def _ac(db, section, ref, evidence, pos=0):
    ac = AcceptanceCriterion(
        section_id=section.id, ref=ref, description=f"c {ref}",
        status=ACStatus.met, evidence=evidence, position=pos,
    )
    db.add(ac); db.flush()
    return ac


def test_suggests_and_applies_from_pr_evidence(client, owner, repo, make_spec_doc, make_issue, db):
    doc = make_spec_doc()
    sec = SpecSection(document_id=doc.id, title="Auth", content="", position=0, level=2)
    db.add(sec); db.flush()
    section_issue = make_issue()
    sec.linked_issue_id = section_issue.id          # section's default attribution
    pr_issue = make_issue()                          # the PR (evidence) resolved a DIFFERENT issue
    _pr(db, repo, pr_issue, 17)
    ac = _ac(db, sec, "AC-1", "done in https://github.com/o/r/pull/17")
    db.flush()

    base = f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/ac-attribution-suggestions"
    r = client.get(base).json()
    assert r["count"] == 1
    s = r["suggestions"][0]
    assert s["ac_ref"] == "AC-1" and s["pr_number"] == 17 and s["source"] == "pr_url"
    assert s["current_issue_number"] == section_issue.number
    assert s["suggested_issue_number"] == pr_issue.number

    ap = client.post(f"{base}/apply", json={}).json()
    assert ap["count"] == 1
    db.refresh(ac)
    assert str(ac.linked_issue_id) == str(pr_issue.id)

    # Re-running now yields nothing: evidence agrees with the attribution.
    assert client.get(base).json()["count"] == 0


def test_no_suggestion_when_evidence_matches_current(client, owner, repo, make_spec_doc, make_issue, db):
    doc = make_spec_doc()
    sec = SpecSection(document_id=doc.id, title="Auth", content="", position=0, level=2)
    db.add(sec); db.flush()
    issue = make_issue()
    sec.linked_issue_id = issue.id
    _pr(db, repo, issue, 5)                           # PR resolves the SAME issue as the section
    _ac(db, sec, "AC-1", "https://github.com/o/r/pull/5")
    db.flush()
    base = f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/ac-attribution-suggestions"
    assert client.get(base).json()["count"] == 0


def test_ambiguous_pr_is_skipped(client, owner, repo, make_spec_doc, make_issue, db):
    doc = make_spec_doc()
    sec = SpecSection(document_id=doc.id, title="Auth", content="", position=0, level=2)
    db.add(sec); db.flush()
    a, b = make_issue(), make_issue()
    _pr(db, repo, a, 9); _pr(db, repo, b, 9)          # PR #9 linked to two issues → ambiguous
    _ac(db, sec, "AC-1", "https://github.com/o/r/pull/9")
    db.flush()
    base = f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/ac-attribution-suggestions"
    assert client.get(base).json()["count"] == 0
