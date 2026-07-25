"""Context assembly for spec generation — pull relevant docs + code + issues into the writer prompt."""

from app.models.agent_trace import AgentRun


class _Creds:
    api_key = "test-key"
    model = "claude-test"


def test_retrieved_context_composes_docs_code_issues(db, repo, make_issue, monkeypatch):
    """One grounding block combining similar docs (context_assembly), code (code_index), and issues."""
    from app.services import spec_writer, context_assembly, code_index

    iss = make_issue()
    iss.title = "Rate limiting middleware"
    db.flush()
    monkeypatch.setattr(
        context_assembly, "assemble",
        lambda *a, **k: {"items": [{"document_title": "Auth Spec", "heading": "Rate limiting",
                                    "content": "Requests are rate limited per token.",
                                    "source_document_id": "d1"}]})
    monkeypatch.setattr(
        code_index, "search",
        lambda db, *, query, repository_id=None, workspace_id=None, limit=10: [
            {"path": "app/api/rate_limit.py", "symbol": "limit", "snippet": "def limit(): ..."}])

    block, note = spec_writer._retrieved_context(db, repo, "rate limiting middleware per token")
    assert "Requests are rate limited per token." in block   # similar spec/doc
    assert "app/api/rate_limit.py" in block                   # relevant code
    assert "Rate limiting middleware" in block                # related issue
    assert note


def test_retrieved_context_repo_less_is_empty(db):
    from app.services import spec_writer
    assert spec_writer._retrieved_context(db, None, "anything") == ("", "")


def test_generate_prepends_retrieved_context(db, owner, repo, make_spec_doc, monkeypatch):
    """The retrieved project context reaches the writer's user prompt on GENERATE."""
    from app.services import spec_writer, chunking, run_engine, run_stream
    from app.services import llm as llm_mod

    doc = make_spec_doc()
    monkeypatch.setattr("app.services.ai_stage_resolver.effective_creds_for_repository",
                        lambda _db, repository, stage: _Creds())
    monkeypatch.setattr(chunking, "reindex_document", lambda _db, d: None)
    monkeypatch.setattr(run_stream, "publish", lambda *a, **k: None)
    monkeypatch.setattr(spec_writer, "_retrieved_context",
                        lambda _db, repository, query, **k: ("<<GROUNDING rate limiting>>", "1 doc"))
    captured = {}

    def fake_stream(system, user, *, model=None, api_key=None, on_delta=None, **kw):
        captured["user"] = user
        return "# Draft\n\n## Goal\nx"
    monkeypatch.setattr(llm_mod, "stream_llm", fake_stream)

    run = AgentRun(status="running", runtime="spec_writer", repository_id=doc.repository_id,
                   agent_user_id=owner.id,
                   engine_input={"document_id": str(doc.id), "prompt": "A rate limiting feature"})
    db.add(run); db.flush()
    run_engine.resolve_engine("spec_writer").execute(db, run)
    assert "<<GROUNDING rate limiting>>" in captured["user"]  # retrieval reached the writer prompt
