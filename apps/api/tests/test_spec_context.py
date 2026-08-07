"""Spec Context tab endpoints — the neighborhood graph + grounded ask."""

from app.models.reference import document_reference_table


def _ctx_url(owner, repo, doc_id):
    return f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc_id}/context"


def test_context_bare_spec(client, db, owner, repo, make_spec_doc):
    doc = make_spec_doc()
    r = client.get(_ctx_url(owner, repo, doc.id))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["document"]["id"] == str(doc.id)
    assert body["references"] == [] and body["backlinks"] == [] and body["issues"] == []
    # The graph always has the spec node at its center.
    assert any(n["type"] == "spec" for n in body["nodes"])


def test_context_surfaces_reference_and_edge(client, db, owner, repo, make_spec_doc):
    spec = make_spec_doc()
    ref = make_spec_doc()
    db.execute(document_reference_table.insert().values(document_id=spec.id, referenced_document_id=ref.id))
    db.flush()

    body = client.get(_ctx_url(owner, repo, spec.id)).json()
    assert [d["id"] for d in body["references"]] == [str(ref.id)]
    assert any(n["id"] == f"doc:{ref.id}" for n in body["nodes"])
    assert any(e["source"] == f"spec:{spec.id}" and e["target"] == f"doc:{ref.id}" and e["kind"] == "references"
               for e in body["edges"])


def test_ask_empty_question_400(client, db, owner, repo, make_spec_doc):
    doc = make_spec_doc()
    r = client.post(f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/ask", json={"question": " "})
    assert r.status_code == 400


def test_ask_without_content_is_graceful(client, db, owner, repo, make_spec_doc):
    doc = make_spec_doc()  # empty body
    r = client.post(f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/ask",
                    json={"question": "what is the scope?"})
    assert r.status_code == 200, r.text
    assert r.json()["citations"] == []   # nothing to ground on
