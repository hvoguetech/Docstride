"""/ask grounds on the whole-repo knowledgebase + related issues, not just the spec's reference
graph (atlas #263 / #204)."""


class _Creds:
    api_key = "test-key"
    model = "claude-test"


def test_ask_pulls_unlinked_doc_from_knowledgebase(client, db, owner, repo, make_spec_doc, monkeypatch):
    from app.models.document import DocumentRevision
    from app.services import ai_stage_resolver
    from app.services import llm as llm_mod

    # A doc elsewhere in the repo, NOT referenced by the spec we ask about.
    other = make_spec_doc()
    orev = db.query(DocumentRevision).filter(DocumentRevision.id == other.current_revision_id).first()
    orev.content_text = "# Billing\n\n## Refund policy\nA refund is issued within 14 days of the request."
    other.title = "Billing Handbook"

    doc = make_spec_doc()
    drev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    drev.content_text = "# Checkout\n\n## Goals\nShip checkout."
    db.flush()

    monkeypatch.setattr(ai_stage_resolver, "effective_creds_for_repository",
                        lambda _db, repository, stage: _Creds())
    captured = {}

    def fake_call(system, user, *, model=None, api_key=None, **k):
        captured["user"] = user
        return "Refunds are issued within 14 days (Billing Handbook)."
    monkeypatch.setattr(llm_mod, "call_llm", fake_call)

    r = client.post(f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/ask",
                    json={"question": "what is the refund policy?"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert "issued within 14 days" in captured["user"]
    assert "Related context from the knowledgebase" in captured["user"]
    assert "Billing Handbook" in body["citations"]


def test_ask_drops_loosely_related_docs(client, db, owner, repo, make_spec_doc, monkeypatch):
    """Precision guard (atlas #263): a doc that only weakly matches the question (partial
    term overlap → relevance below the floor) is NOT dragged into the grounding as noise,
    while a strongly-matching doc still is. Sibling specs share generic vocabulary, so a low
    relevance bar surfaces unrelated docs (e.g. 'Order Management System') as noise."""
    from app.models.document import DocumentRevision
    from app.services import ai_stage_resolver, llm_router
    from app.services import llm as llm_mod

    # Force pure-lexical retrieval so the relevance floor is what's under test (no embed key in CI;
    # pinned here so a local key can't make the semantic path perturb the negative assertion).
    monkeypatch.setattr(llm_router, "embed", lambda *a, **k: None)
    monkeypatch.setattr(llm_router, "embed_many", lambda *a, **k: [])

    # Strongly-related: matches all three query terms → high relevance → kept.
    strong = make_spec_doc()
    srev = db.query(DocumentRevision).filter(DocumentRevision.id == strong.current_revision_id).first()
    srev.content_text = "# Billing\n\n## Refunds\nOur refund policy timeline is fourteen days."
    strong.title = "Refund Policy"

    # Loosely-related: matches only 'policy' → relevance below the floor → dropped as noise.
    noise = make_spec_doc()
    nrev = db.query(DocumentRevision).filter(DocumentRevision.id == noise.current_revision_id).first()
    nrev.content_text = "# Overview\n\nThis document describes our general policy approach and shipping logistics."
    noise.title = "Order Management System"

    doc = make_spec_doc()
    drev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    drev.content_text = "# Checkout\n\n## Goals\nShip checkout."
    db.flush()

    monkeypatch.setattr(ai_stage_resolver, "effective_creds_for_repository",
                        lambda _db, repository, stage: _Creds())
    captured = {}

    def fake_call(system, user, *, model=None, api_key=None, **k):
        captured["user"] = user
        return "The refund policy timeline is fourteen days (Refund Policy)."
    monkeypatch.setattr(llm_mod, "call_llm", fake_call)

    r = client.post(f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/ask",
                    json={"question": "what is the refund policy timeline?"})
    assert r.status_code == 200, r.text
    # The strong match is grounded; the loosely-related doc is filtered out of the prompt.
    assert "fourteen days" in captured["user"]
    assert "shipping logistics" not in captured["user"]
    assert "Order Management System" not in r.json().get("citations", [])


def test_ask_rerank_orders_related_context(client, db, owner, repo, make_spec_doc, monkeypatch):
    """When a cross-encoder reranker is configured, /ask's related-context is ordered by rerank score
    and candidates below the floor are dropped — regardless of the bi-encoder ordering (atlas #263)."""
    from app.models.document import DocumentRevision
    from app.services import ai_stage_resolver, reranker
    from app.services import llm as llm_mod

    a = make_spec_doc()
    ar = db.query(DocumentRevision).filter(DocumentRevision.id == a.current_revision_id).first()
    ar.content_text = "# Alpha\n\nalpha refund content"
    a.title = "Alpha Doc"
    b = make_spec_doc()
    br = db.query(DocumentRevision).filter(DocumentRevision.id == b.current_revision_id).first()
    br.content_text = "# Beta\n\nbeta refund content"
    b.title = "Beta Doc"

    doc = make_spec_doc()
    drev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    drev.content_text = "# Checkout\n\nShip checkout."
    db.flush()

    # Stand in for the cross-encoder: rank Beta high, Alpha below the floor (0.30) so it's dropped.
    def fake_rerank(query, documents, *, top_n=None):
        scored = []
        for i, d in enumerate(documents):
            if "beta" in d.lower():
                scored.append((i, 0.95))
            elif "alpha" in d.lower():
                scored.append((i, 0.10))          # below RERANK_MIN_SCORE
        return sorted(scored, key=lambda x: -x[1])
    monkeypatch.setattr(reranker, "rerank", fake_rerank)

    monkeypatch.setattr(ai_stage_resolver, "effective_creds_for_repository",
                        lambda _db, repository, stage: _Creds())
    captured = {}

    def fake_call(system, user, *, model=None, api_key=None, **k):
        captured["user"] = user
        return "ok"
    monkeypatch.setattr(llm_mod, "call_llm", fake_call)

    r = client.post(f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/ask",
                    json={"question": "refund"})
    assert r.status_code == 200, r.text
    u = captured["user"]
    assert "beta refund content" in u             # top-ranked candidate kept
    assert "alpha refund content" not in u        # below the rerank floor → dropped


def test_ask_grounds_on_related_issues(client, db, owner, repo, make_spec_doc, make_issue, monkeypatch):
    from app.models.document import DocumentRevision
    from app.services import ai_stage_resolver, issue_similarity
    from app.services import llm as llm_mod

    iss = make_issue()
    iss.title = "Refunds fail for annual plans"
    iss.body = "Stripe returns an error when refunding annual subscriptions past day 14."
    db.flush()

    doc = make_spec_doc()
    drev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    drev.content_text = "# Checkout\n\n## Goals\nShip checkout."
    db.flush()

    # Stand in for the embedding-backed similarity search (no OpenAI key in the test env).
    monkeypatch.setattr(issue_similarity, "similar_to_text",
                        lambda *a, **k: [{"number": iss.number, "title": iss.title,
                                          "status": "open", "score": 0.91}])
    monkeypatch.setattr(ai_stage_resolver, "effective_creds_for_repository",
                        lambda _db, repository, stage: _Creds())
    captured = {}

    def fake_call(system, user, *, model=None, api_key=None, **k):
        captured["user"] = user
        return f"See the annual-plan refund bug (Issue #{iss.number})."
    monkeypatch.setattr(llm_mod, "call_llm", fake_call)

    r = client.post(f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/ask",
                    json={"question": "do refunds work for annual plans?"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert "Related issues" in captured["user"]
    assert "Stripe returns an error" in captured["user"]
    assert f"Issue #{iss.number}" in body["citations"]
