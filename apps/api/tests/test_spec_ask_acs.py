"""/ask grounds on the spec's structured acceptance criteria (atlas #263 follow-up).

Regression for: the Builder chat /ask couldn't answer "how many ACs" because it only fed the
(truncated) spec body — the structured acceptance criteria weren't included. Now they are.
"""


class _Creds:
    api_key = "test-key"
    model = "claude-test"


def test_ask_includes_acceptance_criteria(client, db, owner, repo, make_spec_doc, make_section, make_ac, monkeypatch):
    from app.models.document import DocumentRevision
    from app.services import ai_stage_resolver
    from app.services import llm as llm_mod

    doc = make_spec_doc()
    rev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    rev.content_text = "# Spec\n\n## Goals\nShip it."
    sec = make_section(doc, title="Auth")
    for _ in range(3):
        make_ac(sec)
    db.flush()

    monkeypatch.setattr(ai_stage_resolver, "effective_creds_for_repository",
                        lambda _db, repository, stage: _Creds())
    captured = {}

    def fake_call(system, user, *, model=None, api_key=None, **k):
        captured["user"] = user
        return "This spec has 3 acceptance criteria (Acceptance criteria)."
    monkeypatch.setattr(llm_mod, "call_llm", fake_call)

    r = client.post(f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/ask",
                    json={"question": "how many acceptance criteria does this spec have?"})
    assert r.status_code == 200, r.text
    body = r.json()
    # The structured AC block (with the count) reached the model, and is cited.
    assert "This spec defines **3** acceptance criteria" in captured["user"]
    assert "Spec acceptance criteria (3)" in captured["user"]
    assert "Acceptance criteria" in body["citations"]


def test_ask_separates_spec_and_story_acs(client, db, owner, repo, make_spec_doc, make_section, make_ac, make_issue, monkeypatch):
    """A spec decomposed into a plan has per-story ACs (SpecSection.linked_issue_id set). /ask must
    count the spec's OWN acceptance criteria separately from the story-level ones — otherwise "how
    many ACs does this spec have?" is inflated by the decomposition (the atlas #263 confusion)."""
    from app.models.document import DocumentRevision
    from app.services import ai_stage_resolver
    from app.services import llm as llm_mod

    doc = make_spec_doc()
    rev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    rev.content_text = "# Spec\n\n## Goals\nShip it."

    spec_sec = make_section(doc, title="Acceptance criteria")
    for _ in range(2):
        make_ac(spec_sec)                       # 2 spec-level ACs (no linked issue)

    iss = make_issue()
    story_sec = make_section(doc, title="Story: build the thing")
    story_sec.linked_issue_id = iss.id          # a decomposed story section
    for _ in range(5):
        make_ac(story_sec)                       # 5 story-level ACs
    db.flush()

    monkeypatch.setattr(ai_stage_resolver, "effective_creds_for_repository",
                        lambda _db, repository, stage: _Creds())
    captured = {}

    def fake_call(system, user, *, model=None, api_key=None, **k):
        captured["user"] = user
        return "The spec has 2 acceptance criteria (Acceptance criteria)."
    monkeypatch.setattr(llm_mod, "call_llm", fake_call)

    r = client.post(f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/ask",
                    json={"question": "how many acceptance criteria does this spec have?"})
    assert r.status_code == 200, r.text
    u = captured["user"]
    assert "This spec defines **2** acceptance criteria of its own" in u
    assert "Spec acceptance criteria (2)" in u
    assert "Story-level criteria (5 across 1 planned build units)" in u
    assert f"Issue #{iss.number}" in u          # story ACs are tagged with their issue
