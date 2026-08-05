"""Document annotation API (atlas #540) — CRUD + create-issue-from-selection, and the feature gate."""

import pytest

from app.core.config import settings
from app.models.document import Document, DocumentRevision
from app.models.issue import Issue
from app.models.reference import issue_document_table


@pytest.fixture()
def enabled(monkeypatch):
    monkeypatch.setattr(settings, "DOC_ANNOTATIONS_ENABLED", True, raising=False)


@pytest.fixture()
def doc(db, repo, owner):
    d = Document(repository_id=repo.id, title="Spec", author_id=owner.id)
    db.add(d)
    db.flush()
    rev = DocumentRevision(
        document_id=d.id, revision_number=1, editor_id=owner.id, title="Spec",
        content_json={"type": "doc", "format": "markdown", "source": "The OAuth token refresh logic is here."},
        content_html="<p>The OAuth token refresh logic is here.</p>",
        content_text="The OAuth token refresh logic is here.",
    )
    db.add(rev)
    db.flush()
    d.current_revision_id = rev.id
    db.flush()
    return d


def _url(owner, repo, doc, suffix=""):
    return f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/annotations{suffix}"


def test_annotations_404_when_flag_disabled(client, owner, repo, doc):
    assert client.get(_url(owner, repo, doc)).status_code == 404
    assert client.post(_url(owner, repo, doc), json={
        "from_pos": 0, "to_pos": 3, "quoted_text": "The"}).status_code == 404


def test_create_and_list_annotation(client, owner, repo, doc, enabled):
    r = client.post(_url(owner, repo, doc), json={
        "from_pos": 4, "to_pos": 29, "quoted_text": "OAuth token refresh logic",
        "prefix": "The ", "suffix": " is here."})
    assert r.status_code == 201, r.text
    aid = r.json()["id"]
    assert r.json()["status"] == "active"

    listing = client.get(_url(owner, repo, doc))
    assert listing.status_code == 200
    assert [a["id"] for a in listing.json()] == [aid]


def test_create_issue_from_selection(client, owner, repo, doc, enabled, db):
    r = client.post(_url(owner, repo, doc, "/issue"), json={
        "annotation": {"from_pos": 4, "to_pos": 29, "quoted_text": "OAuth token refresh logic"},
        "title": "Fix token refresh", "body": "It leaks."})
    assert r.status_code == 201, r.text
    num, aid = r.json()["issue_number"], r.json()["annotation_id"]

    issue = db.query(Issue).filter(Issue.repository_id == repo.id, Issue.number == num).first()
    assert issue is not None and issue.title == "Fix token refresh"
    # the issue↔doc link carries the annotation id (span-scoped)
    row = db.execute(
        issue_document_table.select().where(issue_document_table.c.issue_id == issue.id)).first()
    assert str(row.annotation_id) == aid
    # the annotation list surfaces the linked issue number
    ann = next(a for a in client.get(_url(owner, repo, doc)).json() if a["id"] == aid)
    assert num in ann["issue_numbers"]


def test_bad_range_rejected(client, owner, repo, doc, enabled):
    r = client.post(_url(owner, repo, doc), json={
        "from_pos": 10, "to_pos": 4, "quoted_text": "x"})
    assert r.status_code == 422


def test_resolve_hides_from_list(client, owner, repo, doc, enabled):
    aid = client.post(_url(owner, repo, doc), json={
        "from_pos": 0, "to_pos": 3, "quoted_text": "The"}).json()["id"]
    assert client.post(_url(owner, repo, doc, f"/{aid}/resolve")).status_code == 200
    assert client.get(_url(owner, repo, doc)).json() == []


def test_delete_annotation(client, owner, repo, doc, enabled):
    aid = client.post(_url(owner, repo, doc), json={
        "from_pos": 0, "to_pos": 3, "quoted_text": "The"}).json()["id"]
    assert client.delete(_url(owner, repo, doc, f"/{aid}")).status_code == 204
    assert client.get(_url(owner, repo, doc)).json() == []


# ── P2: re-anchoring + staleness on read ──────────────────────────────────────


def _add_revision(db, doc, text, owner):
    rev = DocumentRevision(
        document_id=doc.id, revision_number=2, editor_id=owner.id, title="Spec",
        content_json={"type": "doc", "format": "markdown", "source": text},
        content_html=f"<p>{text}</p>", content_text=text,
    )
    db.add(rev)
    db.flush()
    doc.current_revision_id = rev.id
    db.flush()
    return rev


def test_reanchor_on_read_when_quote_shifted(client, owner, repo, doc, enabled, db):
    aid = client.post(_url(owner, repo, doc), json={
        "from_pos": 4, "to_pos": 29, "quoted_text": "OAuth token refresh logic",
        "prefix": "The ", "suffix": " is here."}).json()["id"]
    # The doc is edited: text prepended, so the quote's offset shifts but it still exists.
    new_text = "Prefix added. The OAuth token refresh logic is here."
    rev2 = _add_revision(db, doc, new_text, owner)

    ann = next(a for a in client.get(_url(owner, repo, doc)).json() if a["id"] == aid)
    assert ann["status"] == "active"
    assert ann["revision_id"] == str(rev2.id)          # re-pinned to the current revision
    assert ann["from_pos"] == new_text.index("OAuth token refresh logic")  # offsets refreshed


def test_stale_on_read_when_quote_gone(client, owner, repo, doc, enabled, db):
    aid = client.post(_url(owner, repo, doc), json={
        "from_pos": 4, "to_pos": 29, "quoted_text": "OAuth token refresh logic"}).json()["id"]
    _add_revision(db, doc, "Completely rewritten — that text is gone now.", owner)

    ann = next(a for a in client.get(_url(owner, repo, doc)).json() if a["id"] == aid)
    assert ann["status"] == "stale"


def test_reanchor_endpoint_clears_stale(client, owner, repo, doc, enabled, db):
    aid = client.post(_url(owner, repo, doc), json={
        "from_pos": 4, "to_pos": 29, "quoted_text": "OAuth token refresh logic"}).json()["id"]
    rev2 = _add_revision(db, doc, "Completely rewritten — that text is gone now.", owner)
    assert next(a for a in client.get(_url(owner, repo, doc)).json() if a["id"] == aid)["status"] == "stale"

    # The client found the span in the current rendered doc → persist the fix.
    r = client.post(_url(owner, repo, doc, f"/{aid}/reanchor"), json={
        "from_pos": 0, "to_pos": 10, "quoted_text": "Completely"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "active"
    assert r.json()["revision_id"] == str(rev2.id)
    assert r.json()["quoted_text"] == "Completely"
