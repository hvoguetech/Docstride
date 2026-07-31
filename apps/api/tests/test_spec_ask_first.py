"""Pre-draft ask-first gate + persisted grounding (atlas #401)."""

from app.models.agent_trace import AgentRun
from app.models.document import DocumentRevision, SpecQuestion


class _Creds:
    api_key = "test-key"
    model = "claude-test"


def _base_mocks(monkeypatch, spec_writer, chunking, run_stream):
    monkeypatch.setattr("app.services.ai_stage_resolver.effective_creds_for_repository",
                        lambda _db, repository, stage: _Creds())
    monkeypatch.setattr(chunking, "reindex_document", lambda _db, d: None)
    monkeypatch.setattr(run_stream, "publish", lambda *a, **k: None)


def test_ask_first_insufficient_produces_skeleton_and_questions(db, owner, repo, make_spec_doc, monkeypatch):
    """Thin idea → the gate holds off the full draft and produces a skeleton + captured questions."""
    from app.services import spec_writer, chunking, run_engine, run_stream, document_template
    from app.services import llm as llm_mod

    doc = make_spec_doc()
    _base_mocks(monkeypatch, spec_writer, chunking, run_stream)
    monkeypatch.setattr(spec_writer, "_retrieved_context", lambda *a, **k: ("", {}))
    monkeypatch.setattr(document_template, "resolve_sections",
                        lambda *a, **k: ("t", [{"title": "Goals"}, {"title": "Requirements"}]))
    # Sufficiency verdict = insufficient (call_llm returns the triage JSON).
    monkeypatch.setattr(
        llm_mod, "call_llm",
        lambda system, user, *, model=None, api_key=None, **k:
            '{"sufficient": false, "questions": ["What is the retention policy? [30d | 90d | forever]"]}')
    called = {"stream": False}

    def fake_stream(*a, **k):
        called["stream"] = True
        return "A FULL DRAFT THAT SHOULD NOT HAPPEN"
    monkeypatch.setattr(llm_mod, "stream_llm", fake_stream)

    run = AgentRun(status="running", runtime="spec_writer", repository_id=doc.repository_id,
                   agent_user_id=owner.id, engine_input={"document_id": str(doc.id), "prompt": "thin idea"})
    db.add(run); db.flush()
    outcome = run_engine.resolve_engine("spec_writer").execute(db, run)

    assert outcome.status == "completed"
    assert called["stream"] is False  # it did NOT commit to a full draft
    db.refresh(doc)
    rev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    assert "## Goals" in rev.content_text and "## Requirements" in rev.content_text  # skeleton stubs
    assert "To be drafted" in rev.content_text
    # The blocking question was captured as an answerable clarifying question.
    assert db.query(SpecQuestion).filter(SpecQuestion.document_id == doc.id).count() >= 1


def test_ask_first_sufficient_drafts_normally(db, owner, repo, make_spec_doc, monkeypatch):
    """Enough info → the gate passes and the full draft runs as usual."""
    from app.services import spec_writer, chunking, run_engine, run_stream
    from app.services import llm as llm_mod

    doc = make_spec_doc()
    _base_mocks(monkeypatch, spec_writer, chunking, run_stream)
    monkeypatch.setattr(spec_writer, "_retrieved_context", lambda *a, **k: ("", {}))
    monkeypatch.setattr(llm_mod, "call_llm",
                        lambda system, user, *, model=None, api_key=None, **k: '{"sufficient": true}')
    called = {"stream": False}

    def fake_stream(system, user, *, model=None, api_key=None, on_delta=None, **k):
        called["stream"] = True
        return "# Draft\n\n## Goal\nreal content"
    monkeypatch.setattr(llm_mod, "stream_llm", fake_stream)

    run = AgentRun(status="running", runtime="spec_writer", repository_id=doc.repository_id,
                   agent_user_id=owner.id, engine_input={"document_id": str(doc.id), "prompt": "a detailed idea"})
    db.add(run); db.flush()
    run_engine.resolve_engine("spec_writer").execute(db, run)

    assert called["stream"] is True  # drafted normally
    db.refresh(doc)
    rev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    assert "real content" in rev.content_text


def test_generate_persists_grounding_on_document(db, owner, repo, make_spec_doc, monkeypatch):
    """The grounding counts used for the draft are stamped on the document for the chip."""
    from app.services import spec_writer, chunking, run_engine, run_stream
    from app.services import llm as llm_mod

    doc = make_spec_doc()
    _base_mocks(monkeypatch, spec_writer, chunking, run_stream)
    monkeypatch.setattr(spec_writer, "_retrieved_context",
                        lambda *a, **k: ("<<CTX>>", {"specs": 2, "code": 3, "issues": 1}))
    monkeypatch.setattr(spec_writer, "_sufficiency_check",
                        lambda *a, **k: {"sufficient": True, "questions": []})
    monkeypatch.setattr(llm_mod, "stream_llm",
                        lambda system, user, *, model=None, api_key=None, on_delta=None, **k: "# D\n\n## Goal\nx")

    run = AgentRun(status="running", runtime="spec_writer", repository_id=doc.repository_id,
                   agent_user_id=owner.id, engine_input={"document_id": str(doc.id), "prompt": "idea"})
    db.add(run); db.flush()
    run_engine.resolve_engine("spec_writer").execute(db, run)

    db.refresh(doc)
    assert doc.grounding == {"specs": 2, "code": 3, "issues": 1}
