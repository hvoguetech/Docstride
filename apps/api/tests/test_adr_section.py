"""POST /documents/{id}/adr-section — inline Architecture Decision Record sections.

Auto-numbered + canonically structured; deliberately NOT lock-gated (a decision can land after a
spec is locked), unlike the generic section-create endpoint."""

from app.models.document import SpecSection


def _url(owner, repo, doc):
    return f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/adr-section"


def test_adr_section_is_numbered_and_structured(client, owner, repo, make_spec_doc, db):
    doc = make_spec_doc()
    r1 = client.post(_url(owner, repo, doc), json={"title": "Use event sourcing"})
    assert r1.status_code == 200, r1.text
    assert r1.json()["title"] == "ADR-1: Use event sourcing"

    r2 = client.post(_url(owner, repo, doc), json={"title": "Adopt CQRS"})
    assert r2.json()["title"] == "ADR-2: Adopt CQRS"  # server auto-increments

    adr1 = next(s for s in db.query(SpecSection).filter(SpecSection.document_id == doc.id).all()
                if s.title.startswith("ADR-1"))
    for label in ("**Status:** Proposed", "**Context:**", "**Decision:**",
                  "**Consequences:**", "**Alternatives Considered:**"):
        assert label in adr1.content


def test_adr_allowed_on_locked_spec_but_normal_section_is_not(client, owner, repo, make_spec_doc, db):
    doc = make_spec_doc(is_locked=True)
    # ADR is allowed even though the spec is locked (append-only decision).
    r = client.post(_url(owner, repo, doc), json={"title": "Post-lock decision"})
    assert r.status_code == 200, r.text
    assert r.json()["title"] == "ADR-1: Post-lock decision"
    # A normal structural section is still blocked on a locked spec.
    blocked = client.post(
        f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/sections",
        json={"title": "New feature", "content": "", "position": 0},
    )
    assert blocked.status_code in (423, 403)
