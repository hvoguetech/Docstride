"""pgvector document embeddings + hybrid retrieval (atlas #263 Phase 3).

embed_document_chunks fills the vector column (batched, idempotent); context_assembly blends cosine
similarity so a semantically-relevant chunk is retrieved even with zero literal term overlap, and
falls open to pure lexical when there's no embed key."""

from app.services import context_assembly, chunking, llm_router
from app.models.document import DocumentChunk
from app.models.issue import Issue  # noqa: F401  (configure mappers)

DIM = 1536


def _basis(i: int):  # a unit vector along axis i
    v = [0.0] * DIM
    v[i] = 1.0
    return v


def test_embed_document_chunks_batched_and_idempotent(db, make_spec_doc, monkeypatch):
    doc = make_spec_doc()
    for i in range(3):
        db.add(DocumentChunk(document_id=doc.id, chunk_index=i, content=f"chunk {i}", token_count=4))
    db.flush()
    calls = {"n": 0}

    def fake_embed_many(texts):
        calls["n"] += 1
        return [_basis(0) for _ in texts]

    monkeypatch.setattr(llm_router, "embed_many", fake_embed_many)
    assert chunking.embed_document_chunks(db, doc) == 3
    assert calls["n"] == 1  # ONE batched call for all chunks
    db.flush()  # persist pending embeddings (the real own-session caller commits between runs)
    rows = db.query(DocumentChunk).filter(DocumentChunk.document_id == doc.id).all()
    assert all(r.embedding is not None and r.embedding_model for r in rows)
    # Idempotent: already-embedded chunks are skipped (no second batched call).
    assert chunking.embed_document_chunks(db, doc) == 0
    assert calls["n"] == 1


def test_hybrid_retrieves_semantic_match_without_term_overlap(db, repo, make_spec_doc, monkeypatch):
    doc = make_spec_doc()
    near = DocumentChunk(document_id=doc.id, chunk_index=0, content="login and session handling",
                         token_count=6, embedding=_basis(0), embedding_model="x")
    far = DocumentChunk(document_id=doc.id, chunk_index=1, content="billing invoice totals",
                        token_count=6, embedding=_basis(1), embedding_model="x")
    db.add_all([near, far]); db.flush()
    # Query embeds onto axis 0 → cosine 1.0 with `near`, 0.0 with `far`. The query TERM appears in
    # neither chunk, so a lexical-only retriever would return nothing.
    monkeypatch.setattr(llm_router, "embed", lambda q: _basis(0))
    res = context_assembly.assemble(db, repository_id=repo.id, query="authentication", budget_tokens=10000)
    contents = " ".join(it["content"] for it in res["items"])
    assert "login and session handling" in contents      # semantic hit despite zero term overlap
    assert "billing invoice totals" not in contents       # orthogonal → below the similarity floor


def test_no_embed_key_falls_open_to_lexical(db, repo, make_spec_doc, monkeypatch):
    doc = make_spec_doc()
    db.add(DocumentChunk(document_id=doc.id, chunk_index=0, content="alpha appears here",
                         token_count=4, embedding=_basis(0), embedding_model="x"))
    db.flush()
    monkeypatch.setattr(llm_router, "embed", lambda q: None)  # no key → vector path off
    res = context_assembly.assemble(db, repository_id=repo.id, query="alpha", budget_tokens=10000)
    assert any("alpha appears here" in it["content"] for it in res["items"])  # lexical still works
