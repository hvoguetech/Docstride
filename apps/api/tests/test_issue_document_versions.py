"""Issue ↔ document links are VERSION-SPECIFIC: a link pins the revision it refers to (the current
one by default, or an explicit published version), can be re-pinned, and the list reports the pinned
vs. current version so the UI can show "v2 · v3 available".

DB-backed; skips when the dev Postgres is unreachable (conftest)."""
from __future__ import annotations

from app.models.document import DocumentRevision
from app.models.reference import issue_document_table


def _bump(db, doc, number: int) -> DocumentRevision:
    """Publish a new revision and make it current."""
    rev = DocumentRevision(
        document_id=doc.id, revision_number=number, editor_id=doc.author_id, title=doc.title,
        content_json={"type": "doc", "content": []}, content_html="", content_text=f"v{number}",
    )
    db.add(rev)
    db.flush()
    doc.current_revision_id = rev.id
    db.flush()
    return rev


def _base(owner, repo, issue) -> str:
    return f"/api/v1/repos/{owner.username}/{repo.name}/issues/{issue.number}/documents"


def test_link_pins_current_revision(client, owner, repo, make_issue, make_spec_doc, db):
    issue = make_issue()
    doc = make_spec_doc()
    r = client.post(f"{_base(owner, repo, issue)}/{doc.id}")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["linked_revision_id"] == str(doc.current_revision_id)
    assert body["linked_revision_number"] == 1
    assert body["current_revision_number"] == 1
    assert body["link_is_stale"] is False


def test_link_goes_stale_when_doc_advances_and_can_be_repinned(
    client, owner, repo, make_issue, make_spec_doc, db
):
    issue = make_issue()
    doc = make_spec_doc()
    base = _base(owner, repo, issue)
    assert client.post(f"{base}/{doc.id}").status_code == 200
    rev2 = _bump(db, doc, 2)

    item = client.get(base).json()[0]
    assert item["linked_revision_number"] == 1
    assert item["current_revision_number"] == 2
    assert item["link_is_stale"] is True

    # "Update to latest" — re-link with the current number re-pins the existing link.
    r = client.post(f"{base}/{doc.id}?revision_number=2")
    assert r.status_code == 200, r.text
    assert r.json()["linked_revision_number"] == 2
    assert r.json()["link_is_stale"] is False
    row = db.execute(issue_document_table.select().where(issue_document_table.c.issue_id == issue.id)).first()
    assert row.linked_revision_id == rev2.id


def test_link_can_pin_an_older_version(client, owner, repo, make_issue, make_spec_doc, db):
    issue = make_issue()
    doc = make_spec_doc()
    _bump(db, doc, 2)
    r = client.post(f"{_base(owner, repo, issue)}/{doc.id}?revision_number=1")
    assert r.status_code == 200, r.text
    assert r.json()["linked_revision_number"] == 1
    assert r.json()["current_revision_number"] == 2
    assert r.json()["link_is_stale"] is True


def test_plain_relink_keeps_existing_pin(client, owner, repo, make_issue, make_spec_doc, db):
    """Re-linking without a version is idempotent — it must not silently move the pin."""
    issue = make_issue()
    doc = make_spec_doc()
    base = _base(owner, repo, issue)
    assert client.post(f"{base}/{doc.id}").status_code == 200
    _bump(db, doc, 2)
    r = client.post(f"{base}/{doc.id}")
    assert r.status_code == 200, r.text
    assert r.json()["linked_revision_number"] == 1


def test_unknown_version_is_404(client, owner, repo, make_issue, make_spec_doc, db):
    issue = make_issue()
    doc = make_spec_doc()
    r = client.post(f"{_base(owner, repo, issue)}/{doc.id}?revision_number=9")
    assert r.status_code == 404, r.text


def test_legacy_unpinned_link_reports_no_pin(client, owner, repo, make_issue, make_spec_doc, link_issue_doc, db):
    """Links made before pinning have no revision — they follow latest and are never 'stale'."""
    issue = make_issue()
    doc = make_spec_doc()
    link_issue_doc(issue, doc)   # raw insert, no linked_revision_id
    item = client.get(_base(owner, repo, issue)).json()[0]
    assert item["linked_revision_id"] is None
    assert item["linked_revision_number"] is None
    assert item["current_revision_number"] == 1
    assert item["link_is_stale"] is False


def _events(db, issue):
    from app.models.issue_event import IssueEvent
    return [(e.event_type, e.payload or {}) for e in
            db.query(IssueEvent).filter(IssueEvent.issue_id == issue.id).order_by(IssueEvent.created_at).all()]


def test_link_repin_and_unlink_are_audited(client, owner, repo, make_issue, make_spec_doc, db):
    """Document link changes land in the issue's activity log (the 'what changed' feed)."""
    issue = make_issue()
    doc = make_spec_doc()
    base = _base(owner, repo, issue)
    assert client.post(f"{base}/{doc.id}").status_code == 200
    _bump(db, doc, 2)
    assert client.post(f"{base}/{doc.id}?revision_number=2").status_code == 200
    assert client.post(f"{base}/{doc.id}?revision_number=2").status_code == 200   # no-op: no event
    assert client.delete(f"{base}/{doc.id}").status_code == 204

    ev = _events(db, issue)
    types = [t for t, _ in ev]
    assert types == ["doc_linked", "doc_version_changed", "doc_unlinked"], ev
    assert ev[0][1]["new_value"] == f"{doc.title} (v1)"
    assert ev[1][1] == {"old_value": "v1", "new_value": "v2", "comment": doc.title}
    assert ev[2][1]["old_value"] == doc.title
