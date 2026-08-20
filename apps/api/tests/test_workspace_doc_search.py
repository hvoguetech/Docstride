"""Workspace-wide semantic search over spec content (atlas) — embed → pgvector cosine → rerank →
optional grounded answer. Embeddings/rerank/LLM are mocked so ranking + synthesis are deterministic."""

from app.models.document import Document, DocumentRevision, DocumentChunk, ContextType, DOC_EMBEDDING_DIM


def _vec(hot: int):
    v = [0.0] * DOC_EMBEDDING_DIM
    v[hot] = 1.0
    return v


def _vec2(i: int, a: float, j: int, b: float):
    v = [0.0] * DOC_EMBEDDING_DIM
    v[i], v[j] = a, b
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


def _search(client, ws, **body):
    return client.post(f"/api/v1/workspaces/{ws.slug}/documents/search", json=body)


def test_search_ranks_the_closest_spec_first(client, owner, support_ws, db, monkeypatch):
    from app.services import chunking, llm_router, reranker
    monkeypatch.setattr(chunking, "embed_missing_chunks", lambda db, ids, **k: 0)
    monkeypatch.setattr(reranker, "rerank", lambda q, docs, **k: None)  # rerank off → cosine order
    a = _mk_doc_with_chunk(db, support_ws, owner, "Checkout", "payment methods, refunds, PCI", hot=0)
    _mk_doc_with_chunk(db, support_ws, owner, "Onboarding", "signup and welcome email", hot=1)

    monkeypatch.setattr(llm_router, "embed", lambda q: _vec(0))
    r = _search(client, support_ws, query="how do we handle payments at checkout?")
    assert r.status_code == 200, r.text
    results = r.json()["results"]
    assert results and results[0]["document_id"] == str(a.id)
    assert results[0]["doc_title"] == "Checkout" and results[0]["score"] > 0.9
    assert "payment" in results[0]["snippet"]
    assert all(x["doc_title"] != "Onboarding" for x in results)  # orthogonal → below floor


def test_rerank_reorders_the_hits(client, owner, support_ws, db, monkeypatch):
    from app.services import chunking, llm_router, reranker
    monkeypatch.setattr(chunking, "embed_missing_chunks", lambda db, ids, **k: 0)
    _mk_doc_with_chunk(db, support_ws, owner, "A", "alpha", hot=0)
    _mk_doc_with_chunk(db, support_ws, owner, "B", "beta", hot=2)
    # query is closer to A by cosine (0.8 vs 0.6) — both above the floor
    monkeypatch.setattr(llm_router, "embed", lambda q: _vec2(0, 0.8, 2, 0.6))

    monkeypatch.setattr(reranker, "rerank", lambda q, docs, **k: None)
    assert _search(client, support_ws, query="x").json()["results"][0]["doc_title"] == "A"

    # rerank flips the order → B first
    monkeypatch.setattr(reranker, "rerank", lambda q, docs, **k: [(1, 0.9), (0, 0.1)])
    assert _search(client, support_ws, query="x").json()["results"][0]["doc_title"] == "B"


def test_answer_mode_synthesizes_a_cited_answer(client, owner, support_ws, db, monkeypatch):
    from app.services import chunking, llm_router, reranker, ai_stage_resolver
    import app.services.llm as llm_mod
    monkeypatch.setattr(chunking, "embed_missing_chunks", lambda db, ids, **k: 0)
    monkeypatch.setattr(reranker, "rerank", lambda q, docs, **k: None)
    _mk_doc_with_chunk(db, support_ws, owner, "Checkout", "guest checkout is supported under $500", hot=0)
    monkeypatch.setattr(llm_router, "embed", lambda q: _vec(0))
    monkeypatch.setattr(ai_stage_resolver, "effective_creds",
                        lambda db, ws, stage: type("C", (), {"api_key": "k", "model": "m"})())
    monkeypatch.setattr(llm_mod, "call_llm",
                        lambda system, user, **k: "Yes — guest checkout is supported (Checkout).")

    r = _search(client, support_ws, query="is guest checkout supported?", answer=True)
    assert r.status_code == 200, r.text
    body = r.json()
    assert "guest checkout is supported" in body["answer"]
    assert body["results"][0]["doc_title"] == "Checkout"


def test_empty_query_returns_nothing(client, owner, support_ws, db):
    r = _search(client, support_ws, query="   ")
    assert r.status_code == 200 and r.json() == {"results": [], "count": 0}


def test_search_falls_open_when_embeddings_unavailable(client, owner, support_ws, db, monkeypatch):
    from app.services import chunking, llm_router
    monkeypatch.setattr(chunking, "embed_missing_chunks", lambda db, ids, **k: 0)
    _mk_doc_with_chunk(db, support_ws, owner, "Checkout", "payments", hot=0)
    monkeypatch.setattr(llm_router, "embed", lambda q: None)  # no embed key
    assert _search(client, support_ws, query="payments").json()["results"] == []


def test_answer_folds_in_conversation_history(client, owner, support_ws, db, monkeypatch):
    """A follow-up resolves against prior turns — history is passed into the answer prompt as context."""
    from app.services import chunking, llm_router, reranker, ai_stage_resolver
    import app.services.llm as llm_mod
    monkeypatch.setattr(chunking, "embed_missing_chunks", lambda db, ids, **k: 0)
    monkeypatch.setattr(reranker, "rerank", lambda q, docs, **k: None)
    _mk_doc_with_chunk(db, support_ws, owner, "Checkout", "refunds are allowed within 30 days", hot=0)
    monkeypatch.setattr(llm_router, "embed", lambda q: _vec(0))
    monkeypatch.setattr(ai_stage_resolver, "effective_creds",
                        lambda db, ws, stage: type("C", (), {"api_key": "k", "model": "m"})())
    captured = {}
    monkeypatch.setattr(llm_mod, "call_llm",
                        lambda system, user, **k: captured.update(user=user) or "Within 30 days (Checkout).")

    r = _search(client, support_ws, query="and refunds?", answer=True,
                history=[{"role": "user", "content": "is guest checkout supported?"},
                         {"role": "assistant", "content": "Yes, guest checkout is supported."}])
    assert r.status_code == 200, r.text
    assert "Conversation so far" in captured["user"]
    assert "is guest checkout supported?" in captured["user"]
    assert r.json()["answer"] == "Within 30 days (Checkout)."
