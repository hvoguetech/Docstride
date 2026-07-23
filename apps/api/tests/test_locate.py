"""Locate — cross-artifact search (atlas #394)."""

from app.models.document import DocumentChunk


def _url(owner, repo):
    return f"/api/v1/repos/{owner.username}/{repo.name}/locate"


def test_locate_min_length(client, owner, repo):
    r = client.get(_url(owner, repo), params={"q": "a"})
    assert r.status_code == 422   # q min_length=2


def test_locate_finds_and_stitches(client, db, owner, repo, make_spec_doc, make_issue, link_issue_doc):
    spec = make_spec_doc()
    db.add(DocumentChunk(document_id=spec.id, revision_id=spec.current_revision_id, chunk_index=0,
                         heading="Rate limiting", content="Requests are rate limited per token.", token_count=8))
    iss = make_issue()
    iss.title = "Rate limiting middleware"
    db.flush()
    link_issue_doc(iss, spec)   # issue ↔ spec link (issue_document_table)

    r = client.get(_url(owner, repo), params={"q": "rate"})
    assert r.status_code == 200, r.text
    body = r.json()

    # DEFINED — the spec chunk surfaced.
    assert any(s["id"] == str(spec.id) for s in body["specs"])
    # TRACKED — the issue surfaced AND is stitched to the spec it's linked to.
    matched = [i for i in body["issues"] if i["number"] == iss.number]
    assert matched, body["issues"]
    assert any(sp["id"] == str(spec.id) for sp in matched[0]["specs"])
    # IMPLEMENTED lane is present (empty here — no code indexed in the test).
    assert "code" in body
