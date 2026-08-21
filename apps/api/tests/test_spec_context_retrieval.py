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

    block, counts = spec_writer._retrieved_context(db, repo, "rate limiting middleware per token")
    assert "Requests are rate limited per token." in block   # similar spec/doc
    assert "app/api/rate_limit.py" in block                   # relevant code
    assert "Rate limiting middleware" in block                # related issue
    assert counts == {"specs": 1, "code": 1, "issues": 1}     # structured grounding counts


def test_retrieved_context_repo_less_is_empty(db):
    from app.services import spec_writer
    assert spec_writer._retrieved_context(db, None, "anything") == ("", {})


def _mk_ws(db, owner, repo):
    from app.models.workspace import Workspace
    ws = Workspace(name="SW", slug=f"sw-{owner.id.hex[:8]}", owner_id=owner.id)
    db.add(ws); db.flush()
    repo.workspace_id = ws.id; db.flush()
    return ws


def test_graph_grounding_adds_terms_and_collision(db, owner, repo, monkeypatch):
    """Graph grounding (atlas #647): canonical glossary terms + a blast-radius collision map for the
    RAG-retrieved specs both reach the writer prompt."""
    from app.services import spec_writer, context_assembly, semantica_ingest
    from app.core.config import settings
    from app.models.term_definition import TermDefinition

    ws = _mk_ws(db, owner, repo)
    db.add(TermDefinition(workspace_id=ws.id, term_id=f"ws_{ws.id}:term:oms", label="OMS",
                          definition="Order Management System — owns fulfilment.", status="verified"))
    db.flush()
    monkeypatch.setattr(context_assembly, "assemble",
                        lambda *a, **k: {"items": [{"document_title": "Fulfilment Spec", "heading": "",
                                                    "content": "Orders flow through the OMS.",
                                                    "source_document_id": "d1"}]})
    monkeypatch.setattr(settings, "GRAPH_SVC_URL", "https://graph-svc.example")
    seen = {}
    monkeypatch.setattr(semantica_ingest, "graph_get",
                        lambda path, params: (seen.update(path=path, params=params) or
                                              {"impacted_total": 12, "by_type": {"AC": 7, "Section": 5}}))

    block, counts = spec_writer._retrieved_context(db, repo, "order fulfilment")
    assert "Established terminology" in block and "OMS" in block          # canonical vocabulary
    assert "load-bearing" in block and "Fulfilment Spec" in block         # collision map
    assert "12 downstream item(s)" in block
    assert counts["terms"] == 1
    assert seen["path"] == "/impact" and seen["params"]["node_id"] == f"ws_{ws.id}:d1"


def test_graph_grounding_fail_open_without_graph(db, owner, repo, monkeypatch):
    """No GRAPH_SVC_URL + no glossary → no collision map, no terms count; drafting still gets RAG."""
    from app.services import spec_writer, context_assembly
    from app.core.config import settings

    _mk_ws(db, owner, repo)
    monkeypatch.setattr(context_assembly, "assemble",
                        lambda *a, **k: {"items": [{"document_title": "S", "content": "x",
                                                    "source_document_id": "d1"}]})
    monkeypatch.setattr(settings, "GRAPH_SVC_URL", None)
    block, counts = spec_writer._retrieved_context(db, repo, "q")
    assert "load-bearing" not in block          # no collision map without the graph
    assert "terms" not in counts                 # no glossary → no terms key


def test_writer_contract_prefers_asking_over_guessing():
    """The locked writer contract tells it to ask, not invent, when a required section lacks info."""
    from app.services.spec_writer import _compose_system
    sys = _compose_system("voice", [{"title": "Goals"}]).lower()
    assert "do not invent facts" in sys
    assert "prefer asking over assuming" in sys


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
                        lambda _db, repository, query, **k: ("<<GROUNDING rate limiting>>", {"specs": 1}))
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
