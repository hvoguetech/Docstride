"""POST /documents/{doc}/sections/{sec}/acceptance-criteria/{ac}/link-issue (atlas #361).

AC-level attribution: set an AC's implementing issue (overrides its section), clear it back
to inherit, and reject an issue that isn't in this repository."""

from app.models.document import SpecSection, AcceptanceCriterion, ACStatus


def _section_and_ac(db, doc):
    sec = SpecSection(document_id=doc.id, title="Auth", content="", position=0, level=2)
    db.add(sec); db.flush()
    ac = AcceptanceCriterion(section_id=sec.id, ref="AC-1", description="c", status=ACStatus.not_met, position=0)
    db.add(ac); db.flush()
    return sec, ac


def _url(owner, repo, doc, sec, ac):
    return f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/sections/{sec.id}/acceptance-criteria/{ac.id}/link-issue"


def test_link_and_clear_ac_issue(client, owner, repo, make_spec_doc, make_issue, db):
    doc = make_spec_doc()
    sec, ac = _section_and_ac(db, doc)
    issue = make_issue()

    r = client.post(_url(owner, repo, doc, sec, ac), json={"issue_id": str(issue.id)})
    assert r.status_code == 200
    assert r.json()["linked_issue_id"] == str(issue.id)

    r = client.post(_url(owner, repo, doc, sec, ac), json={"issue_id": None})
    assert r.status_code == 200
    assert r.json()["linked_issue_id"] is None


def test_link_rejects_foreign_issue(client, owner, repo, make_spec_doc, db, make_user):
    from app.models.repository import Repository, RepositoryVisibility
    from app.models.issue import Issue, IssueState
    doc = make_spec_doc()
    sec, ac = _section_and_ac(db, doc)
    # An issue in a DIFFERENT repository must not be linkable here.
    other_repo = Repository(name="other", owner_id=owner.id, visibility=RepositoryVisibility.PRIVATE)
    db.add(other_repo); db.flush()
    foreign = Issue(repository_id=other_repo.id, number=9001, title="x", author_id=owner.id, state=IssueState.OPEN)
    db.add(foreign); db.flush()

    r = client.post(_url(owner, repo, doc, sec, ac), json={"issue_id": str(foreign.id)})
    assert r.status_code == 404
