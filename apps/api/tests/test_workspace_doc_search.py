"""Workspace-wide semantic search over spec content (atlas) — embed the query, rank chunks by pgvector
cosine across every spec in the workspace. Embeddings are mocked (unit vectors) so ranking is exact."""

from app.models.document import Document, DocumentRevision, DocumentChunk, ContextType, DOC_EMBEDDING_DIM


def _vec(hot: int):
    v = [0.0] * DOC_EMBEDDING_DIM
    v[hot] = 1.0
    return v


def _mk_doc_with_chunk(db, ws, owner, title, content, hot):
    doc = Document(workspace_id=ws.id, title=title, author_id=owner.id,
                   authored_by_type="human", context_type=ContextType.durable_knowledge)
    db.add(doc)
    db.flush()
    rev = DocumentRevision(document_id=doc.id, revision_number=1, editor_id=owner.id, title=title,
                           content_json={}, content_html="", content_text=content, summary="live")
    db.add(rev)
    db.flush()
    doc.current_revision_id = rev.id
    db.add(DocumentChunk(document_id=doc.id, revision_id=rev.id, chunk_index=0, heading=title,
                         content=content, token_count=10, embedding=_vec(hot), embedding_model="test"))
    db.commit()
    return doc


def test_search_ranks_the_closest_spec_first(client, owner, support_ws, db, monkeypatch):
    from app.services import chunking, llm_router
    monkeypatch.setattr(chunking, "embed_missing_chunks", lambda db, ids, **k: 0)  # skip backfill
    a = _mk_doc_with_chunk(db, support_ws, owner, "Checkout", "payment methods, refunds, PCI", hot=0)
    _mk_doc_with_chunk(db, support_ws, owner, "Onboarding", "signup and welcome email", hot=1)

    # The query embeds to Checkout's vector → Checkout ranks first, Onboarding (orthogonal) drops below floor.
    monkeypatch.setattr(llm_router, "embed", lambda q: _vec(0))
    r = client.post(f"/api/v1/workspaces/{support_ws.slug}/documents/search",
                    json={"query": "how do we handle payments at checkout?"})
    assert r.status_code == 200, r.text
    results = r.json()["results"]
    assert results, "expected at least one hit"
    assert results[0]["document_id"] == str(a.id)
    assert results[0]["doc_title"] == "Checkout"
    assert results[0]["score"] > 0.9
    assert "payment" in results[0]["snippet"]
    # the orthogonal doc is below the similarity floor → excluded
    assert all(x["doc_title"] != "Onboarding" for x in results)


def test_empty_query_returns_nothing(client, owner, support_ws, db):
    r = client.post(f"/api/v1/workspaces/{support_ws.slug}/documents/search", json={"query": "   "})
    assert r.status_code == 200 and r.json() == {"results": [], "count": 0}


def test_search_falls_open_when_embeddings_unavailable(client, owner, support_ws, db, monkeypatch):
    from app.services import chunking, llm_router
    monkeypatch.setattr(chunking, "embed_missing_chunks", lambda db, ids, **k: 0)
    _mk_doc_with_chunk(db, support_ws, owner, "Checkout", "payments", hot=0)
    monkeypatch.setattr(llm_router, "embed", lambda q: None)  # no embed key
    r = client.post(f"/api/v1/workspaces/{support_ws.slug}/documents/search", json={"query": "payments"})
    assert r.status_code == 200 and r.json()["results"] == []
