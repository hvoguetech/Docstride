"""/ask includes the AI's build-time decision trail — read-only (atlas #401)."""


class _Creds:
    api_key = "test-key"
    model = "claude-test"


def test_ask_includes_grounding_in_decision_trail(client, db, owner, repo, make_spec_doc, monkeypatch):
    from app.models.document import DocumentRevision
    from app.services import ai_stage_resolver
    from app.services import llm as llm_mod

    doc = make_spec_doc()
    rev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    rev.content_text = "# Spec\n\n## Goals\nShip it."
    doc.grounding = {"specs": 2, "code": 1, "issues": 0}
    db.flush()

    monkeypatch.setattr(ai_stage_resolver, "effective_creds_for_repository",
                        lambda _db, repository, stage: _Creds())
    captured = {}

    def fake_call(system, user, *, model=None, api_key=None, **k):
        captured["user"] = user
        return "It was grounded on 2 specs and 1 code ref (Grounding)."
    monkeypatch.setattr(llm_mod, "call_llm", fake_call)

    r = client.post(f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/ask",
                    json={"question": "what was this grounded on?"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert "Grounding" in body["citations"]   # decision-trail source is cited
    assert "2 specs" in captured["user"]       # the grounding block reached the model
    assert "Ship it." in captured["user"]      # the spec content is still included
