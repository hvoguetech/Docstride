"""GitHub-style line-range comments on documents (atlas #254).

A review comment can pin to a 1-based inclusive line span of a revision (line_start/line_end),
round-tripping through create + list. Doc-level comments keep null anchors (backward compatible).
"""


def _url(owner, repo, doc_id):
    return f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc_id}/comments"


def test_line_range_comment_roundtrip(client, owner, repo, make_spec_doc):
    doc = make_spec_doc()
    r = client.post(_url(owner, repo, doc.id),
                    json={"body": "tighten this section", "line_start": 3, "line_end": 5,
                          "revision_number": 1})
    assert r.status_code in (200, 201), r.text
    body = r.json()
    assert body["line_start"] == 3 and body["line_end"] == 5

    lst = client.get(_url(owner, repo, doc.id))
    assert lst.status_code == 200, lst.text
    assert any(c["line_start"] == 3 and c["line_end"] == 5 for c in lst.json())


def test_doc_level_comment_has_null_anchor(client, owner, repo, make_spec_doc):
    doc = make_spec_doc()
    r = client.post(_url(owner, repo, doc.id),
                    json={"body": "overall looks good", "revision_number": 1})
    assert r.status_code in (200, 201), r.text
    assert r.json()["line_start"] is None and r.json()["line_end"] is None


def test_line_start_must_be_positive(client, owner, repo, make_spec_doc):
    doc = make_spec_doc()
    r = client.post(_url(owner, repo, doc.id),
                    json={"body": "bad anchor", "line_start": 0, "line_end": 2})
    assert r.status_code == 422  # ge=1 on the schema
