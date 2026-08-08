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
