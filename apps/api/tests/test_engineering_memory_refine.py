"""Engineering Memory P1.5 — diff-grounding + decoupled async refine (embed/verify/dedup) (#527).

Offline: LLM boundary + creds + the embedding function are patched. Covers the change digest, the
diff-grounded reflect prompt, the verify stage (confidence + unsupported-field flagging), the unit
dedup stage (dismiss near-duplicates of promoted units), and the post-commit enqueue hook.
"""

from __future__ import annotations

from app.models.agent_trace import AgentRun, AgentTraceEvent
from app.models.run_lesson import RunLesson, EMBEDDING_DIM
from app.services import engineering_memory as em, run_files


class _Creds:
    api_key = "test-key"
    model = "claude-test"


def _vec_for(text: str):
    """Deterministic one-hot embedding: identical text → identical vector (cosine dist 0),
    different text → (almost surely) orthogonal (cosine dist 1). Lets us test dedup offline."""
    key = (text or "").strip().lower()
    idx = sum(ord(c) for c in key[:16]) % EMBEDDING_DIM
    return [1.0 if i == idx else 0.0 for i in range(EMBEDDING_DIM)]


def _run_with_edit(db, repo, ws, *, new_string="ROTATE_TOKEN_MARKER") -> AgentRun:
    run = AgentRun(status="completed", runtime="coding_agent", repository_id=repo.id,
                   workspace_id=ws.id, agent_user_id=repo.owner_id, cwd="/app",
                   outcome="hardened auth")
    db.add(run); db.flush()
    db.add(AgentTraceEvent(run_id=run.id, seq=0, type="tool_use", tool_name="Edit",
                           payload={"file_path": "app/services/auth.py",
                                    "old_string": "return token", "new_string": new_string}))
    db.add(AgentTraceEvent(run_id=run.id, seq=1, type="tool_use", tool_name="Write",
                           payload={"file_path": "tests/test_auth.py", "content": "def test_x(): ..."}))
    db.flush()
    return run


# ── change digest + diff-grounding ─────────────────────────────────────────────────

def test_build_change_digest(db, repo, support_ws):
    run = _run_with_edit(db, repo, support_ws)
    digest = run_files.build_change_digest(db, run)
    assert "EDIT app/services/auth.py" in digest and "ROTATE_TOKEN_MARKER" in digest
    assert "WRITE tests/test_auth.py" in digest


def test_reflect_prompt_is_diff_grounded(db, repo, support_ws, make_issue, monkeypatch):
    from app.core.config import settings
    from app.services import run_engine, run_stream
    from app.services import llm as llm_mod
    monkeypatch.setattr(settings, "ENGINEERING_MEMORY_ENABLED", True)
    monkeypatch.setattr("app.services.ai_stage_resolver.effective_creds_for_repository",
                        lambda _db, r, s: _Creds())
    monkeypatch.setattr(run_stream, "publish", lambda *a, **k: None)
    captured = {}

    def fake(system, user, **k):
        captured["user"] = user
        return '{"record": {"task": "harden auth"}, "units": []}'
    monkeypatch.setattr(llm_mod, "stream_llm", fake)

    src = _run_with_edit(db, repo, support_ws, new_string="PKCE_FLOW_MARKER")
    src.issue_id = make_issue().id; db.flush()
    reflect = AgentRun(status="running", runtime="reflect", repository_id=repo.id,
                       engine_input={"source_run_id": str(src.id)})
    db.add(reflect); db.flush()
    run_engine.resolve_engine("reflect").execute(db, reflect)

    assert "Code changes made in this run" in captured["user"]
    assert "PKCE_FLOW_MARKER" in captured["user"]      # the real diff is in the extraction prompt


# ── verify stage ────────────────────────────────────────────────────────────────────

def test_verify_sets_confidence_and_flags_unsupported(db, repo, support_ws, monkeypatch):
    from app.services import llm as llm_mod
    monkeypatch.setattr("app.services.ai_stage_resolver.effective_creds_for_repository",
                        lambda _db, r, s: _Creds())
    monkeypatch.setattr(llm_mod, "stream_llm", lambda s, u, **k: (
        '{"confidence": 0.4, "fields": {"root_cause": "unsupported", "decision": "supported",'
        ' "tradeoffs": "unclear"}, "notes": "root cause is not visible in the diff"}'))

    run = _run_with_edit(db, repo, support_ws)
    record = em.EngineeringMemoryRecord(task="Harden auth", root_cause="a race condition",
                                        decision="rotate tokens", units=[])
    doc = em.write_record(db, run, repo, record, issue_ref=None); db.flush()

    res = em._verify_record(db, doc)
    db.refresh(doc)
    assert doc.confidence == 0.4
    assert res["unsupported"] == ["root_cause"]
    assert any(isinstance(d, dict) and d.get("type") == "verify" for d in doc.derived_from)


def test_verify_skips_without_creds(db, repo, support_ws, monkeypatch):
    monkeypatch.setattr("app.services.ai_stage_resolver.effective_creds_for_repository",
                        lambda _db, r, s: type("C", (), {"api_key": None, "model": "m"})())
    run = _run_with_edit(db, repo, support_ws)
    doc = em.write_record(db, run, repo,
                          em.EngineeringMemoryRecord(task="t", units=[]), issue_ref=None)
    db.flush()
    assert em._verify_record(db, doc) == {"skipped": "no creds"}


# ── unit dedup stage ────────────────────────────────────────────────────────────────

def test_dedup_dismisses_duplicate_of_promoted_unit(db, repo, support_ws, monkeypatch):
    from app.services import lesson_memory, llm_router
    monkeypatch.setattr(llm_router, "embed", lambda text, *a, **k: _vec_for(text))

    promoted = RunLesson(repository_id=repo.id, lesson="Use uv for dependency management",
                         scope_kind="repo", status="promoted")
    db.add(promoted); db.flush()
    lesson_memory.embed_lesson(db, promoted); db.flush()

    run = AgentRun(status="completed", repository_id=repo.id, workspace_id=support_ws.id,
                   agent_user_id=repo.owner_id)
    db.add(run); db.flush()
    record = em.EngineeringMemoryRecord(task="x", units=[
        em.MemoryUnit(unit_type="lesson", statement="Use uv for dependency management", scope_kind="repo"),
        em.MemoryUnit(unit_type="gotcha", statement="A completely separate and distinct insight", scope_kind="repo"),
    ])
    doc = em.write_record(db, run, repo, record, issue_ref=None)
    em.write_units(db, run, record, document=doc); db.flush()

    res = em._dedup_units(db, doc)
    assert res["dismissed"] == 1
    status = {u.lesson: u.status for u in
              db.query(RunLesson).filter(RunLesson.record_document_id == doc.id).all()}
    assert status["Use uv for dependency management"] == "dismissed"
    assert status["A completely separate and distinct insight"] == "proposed"


# ── enqueue hook ────────────────────────────────────────────────────────────────────

def test_maybe_refine_enqueues_for_reflect_record(monkeypatch):
    from app.tasks import agent_tasks
    calls = []
    monkeypatch.setattr(agent_tasks.refine_engineering_memory, "delay",
                        lambda *a, **k: calls.append(a))

    outcome = type("O", (), {"detail": {"record_document_id": "doc-123", "lessons_proposed": 2}})()
    agent_tasks._maybe_refine_engineering_memory(type("R", (), {"runtime": "reflect"})(), outcome)
    assert calls == [("doc-123",)]

    calls.clear()
    agent_tasks._maybe_refine_engineering_memory(type("R", (), {"runtime": "coding_agent"})(), outcome)
    assert calls == []                                  # non-reflect run → no refine

    no_doc = type("O", (), {"detail": {"lessons_proposed": 0}})()
    agent_tasks._maybe_refine_engineering_memory(type("R", (), {"runtime": "reflect"})(), no_doc)
    assert calls == []                                  # no record → no refine
