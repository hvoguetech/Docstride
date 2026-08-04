"""Release-from-spec SCOPE seeding (atlas): a release seeded from a decomposed spec takes the
spec's implementing issues as its scope (not a single stub). A stub is created only when the spec
has no decomposition, and issues already committed to another release are never stolen."""

from app.models.document import SpecSection
from app.models.issue import Issue
from app.models.release import Release, ReleaseState


def _create(client, owner, repo, doc):
    return client.post(f"/api/v1/repos/{owner.username}/{repo.name}/releases",
                       json={"spec_document_id": str(doc.id)})


def test_release_from_decomposed_spec_attaches_its_issues(client, owner, repo, make_spec_doc, make_issue, db):
    doc = make_spec_doc()
    a = SpecSection(document_id=doc.id, title="Auth", content="", position=0, level=2)
    b = SpecSection(document_id=doc.id, title="Billing", content="", position=1, level=2)
    db.add_all([a, b]); db.flush()
    i1, i2 = make_issue(), make_issue()
    a.linked_issue_id = i1.id
    b.linked_issue_id = i2.id
    db.flush()

    r = _create(client, owner, repo, doc)
    assert r.status_code == 201, r.text
    rel_id = r.json()["id"]
    in_release = db.query(Issue).filter(Issue.release_id == rel_id).all()
    # exactly the spec's two implementing issues — no stub
    assert {str(i.id) for i in in_release} == {str(i1.id), str(i2.id)}


def test_release_from_undecomposed_spec_creates_a_stub(client, owner, repo, make_spec_doc, db):
    doc = make_spec_doc()  # no sections / no linked issues
    r = _create(client, owner, repo, doc)
    assert r.status_code == 201, r.text
    in_release = db.query(Issue).filter(Issue.release_id == r.json()["id"]).all()
    assert len(in_release) == 1 and in_release[0].title == doc.title  # single stub 'implement this spec'


def test_release_from_spec_does_not_steal_a_committed_issue(client, owner, repo, make_spec_doc, make_issue, db):
    doc = make_spec_doc()
    sec = SpecSection(document_id=doc.id, title="Auth", content="", position=0, level=2)
    db.add(sec); db.flush()
    other = Release(repository_id=repo.id, name="held", state=ReleaseState.PLANNED, owner_id=owner.id)
    db.add(other); db.flush()
    iss = make_issue(); iss.release_id = other.id  # already in another release
    sec.linked_issue_id = iss.id
    db.flush()

    r = _create(client, owner, repo, doc)
    assert r.status_code == 201, r.text
    db.refresh(iss)
    assert str(iss.release_id) == str(other.id)  # left in its release, not moved/duplicated
    # decomposed spec → no stub either
    assert db.query(Issue).filter(Issue.release_id == r.json()["id"]).count() == 0
