"""Engineering Memory P2 — authoritative files/components + component aggregation (atlas #521).

Covers the deterministic derivation (path normalization, component + is_test tagging), the reflect
wiring that persists RunFileChange linked to the record, and the "what do we know about component
X?" aggregation + its read API. The LLM boundary + workspace creds are patched (offline).
"""

from __future__ import annotations

from app.models.agent_trace import AgentRun, AgentTraceEvent
from app.models.run_file_change import RunFileChange
from app.services import run_files


class _Creds:
    api_key = "test-key"
    model = "claude-test"


_RECORD_JSON = (
    '{"record": {"task": "Harden auth", "outcome": "success", "decision": "rotate tokens",'
    ' "files_changed": ["WRONG_GUESS.py"], "regression_tests": [], "related_components": ["nope"]},'
    ' "units": [{"unit_type": "decision", "statement": "Rotate refresh tokens on use",'
    ' "scope_kind": "repo"}]}'
)


def _run_with_edits(db, repo, *, issue=None, ws=None) -> AgentRun:
    run = AgentRun(status="completed", runtime="coding_agent", repository_id=repo.id,
                   issue_id=(issue.id if issue else None),
                   workspace_id=(ws.id if ws else None), outcome="hardened auth")
    db.add(run); db.flush()
    steps = [
        ("Edit", {"file_path": "app/services/auth.py"}),
        ("Write", {"file_path": "app/services/auth.py"}),      # upgrades auth.py to 'write'
        ("Edit", {"file_path": "tests/test_auth.py"}),
        ("NotebookEdit", {"notebook_path": "analysis/nb.ipynb"}),
        ("Read", {"file_path": "app/services/other.py"}),      # not a change → ignored
        ("Bash", {"command": "pytest -q"}),                    # not a file → ignored
    ]
    for i, (tool, payload) in enumerate(steps):
        db.add(AgentTraceEvent(run_id=run.id, seq=i, type="tool_use", tool_name=tool, payload=payload))
    db.flush()
    return run


# ── deterministic helpers ─────────────────────────────────────────────────────────

def test_component_and_test_classification():
    assert run_files.component_for("app/services/auth.py") == "app/services"
    assert run_files.component_for("README.md") == "(root)"
    assert run_files.is_test_path("tests/test_auth.py") is True
    assert run_files.is_test_path("app/foo.test.ts") is True
    assert run_files.is_test_path("app/services/auth.py") is False


def test_normalize_path_relativizes_against_cwd():
    assert run_files._normalize_path("/w/repo/app/x.py", "/w/repo") == "app/x.py"
    # no cwd match → cut at a source anchor
    assert run_files._normalize_path("/home/u/proj/apps/api/app/x.py", None) == "apps/api/app/x.py"
    # already relative → kept
    assert run_files._normalize_path("app/services/auth.py", None) == "app/services/auth.py"


def test_derive_file_changes(db, repo):
    run = _run_with_edits(db, repo)
    changes = run_files.derive_file_changes(db, run)
    by_path = {c["file_path"]: c for c in changes}
    assert set(by_path) == {"app/services/auth.py", "tests/test_auth.py", "analysis/nb.ipynb"}
    assert by_path["app/services/auth.py"]["change_kind"] == "write"     # Edit then Write
    assert by_path["app/services/auth.py"]["component_key"] == "app/services"
    assert by_path["tests/test_auth.py"]["is_test"] is True
    assert by_path["analysis/nb.ipynb"]["component_key"] == "analysis"


# ── reflect wiring: authoritative override + persisted graph ───────────────────────

def test_reflect_persists_file_changes_linked_to_record(db, repo, support_ws, make_issue,
                                                        monkeypatch):
    from app.core.config import settings
    from app.models.document import Document, ContextType
    from app.services import run_engine, run_stream
    from app.services import llm as llm_mod
    monkeypatch.setattr(settings, "ENGINEERING_MEMORY_ENABLED", True)
    monkeypatch.setattr("app.services.ai_stage_resolver.effective_creds_for_repository",
                        lambda _db, r, stage: _Creds())
    monkeypatch.setattr(run_stream, "publish", lambda *a, **k: None)
    monkeypatch.setattr(llm_mod, "stream_llm", lambda s, u, **k: _RECORD_JSON)

    src = _run_with_edits(db, repo, issue=make_issue(), ws=support_ws)
    reflect = AgentRun(status="running", runtime="reflect", repository_id=repo.id,
                       engine_input={"source_run_id": str(src.id)})
    db.add(reflect); db.flush()
    run_engine.resolve_engine("reflect").execute(db, reflect)

    doc = db.query(Document).filter(Document.workspace_id == support_ws.id,
                                    Document.context_type == ContextType.decision).one()
    rows = db.query(RunFileChange).filter(RunFileChange.record_document_id == doc.id).all()
    assert {r.file_path for r in rows} == {"app/services/auth.py", "tests/test_auth.py",
                                           "analysis/nb.ipynb"}
    assert all(r.run_id == src.id and r.repository_id == repo.id for r in rows)
    # authoritative override: the LLM's "WRONG_GUESS.py" never reaches the record body
    rev = doc.revisions[0]
    assert "WRONG_GUESS.py" not in rev.content_text
    assert "app/services/auth.py" in rev.content_text and "tests/test_auth.py" in rev.content_text


def test_component_aggregation(db, repo, support_ws, make_issue, monkeypatch):
    from app.core.config import settings
    from app.services import run_engine, run_stream
    from app.services import llm as llm_mod
    monkeypatch.setattr(settings, "ENGINEERING_MEMORY_ENABLED", True)
    monkeypatch.setattr("app.services.ai_stage_resolver.effective_creds_for_repository",
                        lambda _db, r, stage: _Creds())
    monkeypatch.setattr(run_stream, "publish", lambda *a, **k: None)
    monkeypatch.setattr(llm_mod, "stream_llm", lambda s, u, **k: _RECORD_JSON)

    src = _run_with_edits(db, repo, issue=make_issue(), ws=support_ws)
    reflect = AgentRun(status="running", runtime="reflect", repository_id=repo.id,
                       engine_input={"source_run_id": str(src.id)})
    db.add(reflect); db.flush()
    run_engine.resolve_engine("reflect").execute(db, reflect)

    comps = {c["component_key"]: c for c in run_files.list_components(db, repo.id)}
    assert "app/services" in comps and comps["app/services"]["runs"] == 1

    know = run_files.component_knowledge(db, repo.id, "app/services")
    assert [f["file_path"] for f in know["files"]] == ["app/services/auth.py"]
    assert len(know["records"]) == 1
    # the record's unit (a proposed lesson) is reachable via the component
    assert any(l["unit_type"] == "decision" for l in know["lessons"])


# ── read API ───────────────────────────────────────────────────────────────────────

def test_component_api(client, db, owner, repo, support_ws):
    from app.models.document import Document, ContextType, ContextStatus
    doc = Document(repository_id=repo.id, workspace_id=support_ws.id, title="EM rec",
                   author_id=owner.id, context_type=ContextType.decision,
                   context_status=ContextStatus.active, authored_by_type="agent")
    db.add(doc); db.flush()
    run = AgentRun(status="completed", repository_id=repo.id, workspace_id=support_ws.id)
    db.add(run); db.flush()
    db.add(RunFileChange(run_id=run.id, record_document_id=doc.id, repository_id=repo.id,
                         workspace_id=support_ws.id, file_path="app/api/documents.py",
                         component_key="app/api", change_kind="edit", is_test=False))
    db.commit()

    r = client.get(f"/api/v1/repos/{owner.username}/{repo.name}/memory/components")
    assert r.status_code == 200
    assert any(c["component_key"] == "app/api" and c["files"] == 1 for c in r.json())

    r = client.get(f"/api/v1/repos/{owner.username}/{repo.name}/memory/components/app/api")
    assert r.status_code == 200
    body = r.json()
    assert body["component_key"] == "app/api"
    assert [f["file_path"] for f in body["files"]] == ["app/api/documents.py"]
    assert body["records"][0]["title"] == "EM rec"
