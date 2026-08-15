"""Draft version workflow (atlas) — stage a next version via revisions(draft=True), keeping the live
version frozen, then publish (draft→current) or discard (drop the draft). Single draft row per doc."""

from app.models.document import DocumentRevision


def _rev_url(owner, repo, doc):
    return f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/revisions"


def _seed(db, doc, text):
    rev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    rev.content_text = text
    rev.content_html = text
    rev.content_json = {"type": "doc", "format": "markdown", "source": text}
    db.flush()


def test_draft_stage_accumulate_publish(client, db, owner, repo, make_spec_doc):
    doc = make_spec_doc()
    _seed(db, doc, "# Spec\n\nv1 live.")
    live_rev_id = doc.current_revision_id

    # Stage a draft — live pointer must NOT move; a draft pointer appears.
    r = client.post(_rev_url(owner, repo, doc),
                    json={"content_text": "# Spec\n\nv2 draft.", "content_html": "x",
                          "content_json": {"t": 1}, "draft": True, "summary": "stage"})
    assert r.status_code == 201, r.text
    draft_num = r.json()["revision_number"]
    db.refresh(doc)
    assert doc.current_revision_id == live_rev_id          # live frozen
    assert doc.draft_revision_id is not None               # draft opened
    assert doc.draft_revision_id != live_rev_id

    # A second draft edit OVERWRITES the same draft row (one draft per doc), same number.
    r2 = client.post(_rev_url(owner, repo, doc),
                     json={"content_text": "# Spec\n\nv2 draft, refined.", "content_html": "x",
                           "content_json": {"t": 2}, "draft": True})
    assert r2.status_code == 201, r2.text
    assert r2.json()["revision_number"] == draft_num
    db.refresh(doc)
    assert doc.draft_revision_id is not None
    # exactly two revision rows exist (live + the single draft)
    assert db.query(DocumentRevision).filter(DocumentRevision.document_id == doc.id).count() == 2

    # revisions listing marks live vs draft
    listing = client.get(_rev_url(owner, repo, doc)).json()
    live = next(x for x in listing if x["is_live"])
    draft = next(x for x in listing if x["is_draft"])
    assert live["id"] == str(live_rev_id) and "v1 live" not in (draft.get("summary") or "")

    # Publish → the draft becomes live; draft pointer clears.
    pr = client.post(f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/publish")
    assert pr.status_code == 200, pr.text
    db.refresh(doc)
    assert doc.draft_revision_id is None
    live_now = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    assert "v2 draft, refined." in live_now.content_text
    # publishing with no draft now 400s
    assert client.post(f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/publish").status_code == 400


def test_draft_discard_leaves_live_untouched(client, db, owner, repo, make_spec_doc):
    doc = make_spec_doc()
    _seed(db, doc, "# Spec\n\nlive body.")
    live_rev_id = doc.current_revision_id

    client.post(_rev_url(owner, repo, doc),
                json={"content_text": "throwaway draft", "content_html": "x",
                      "content_json": {"t": 1}, "draft": True})
    db.refresh(doc)
    draft_id = doc.draft_revision_id
    assert draft_id is not None

    # Discard → draft row deleted, live untouched.
    d = client.delete(f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/draft")
    assert d.status_code == 204, d.text
    db.refresh(doc)
    assert doc.draft_revision_id is None
    assert doc.current_revision_id == live_rev_id
    assert db.query(DocumentRevision).filter(DocumentRevision.id == draft_id).first() is None
    live = db.query(DocumentRevision).filter(DocumentRevision.id == live_rev_id).first()
    assert "live body." in live.content_text
    # discard is idempotent — 204 with no draft
    assert client.delete(f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/draft").status_code == 204
