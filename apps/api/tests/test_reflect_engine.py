"""Reflection memory — ReflectionEngine, the close-trigger, and the review API (atlas #259).

Offline: the LLM boundary + workspace creds are patched. Covers: distilling a source run's trace
into proposed RunLesson rows, the opt-in auto-trigger + its guards, and the human-gated
promote/dismiss review flow.
"""

from __future__ import annotations

import pytest

from app.models.agent_trace import AgentRun, AgentTraceEvent
from app.models.run_lesson import RunLesson


class _Creds:
    api_key = "test-key"
    model = "claude-test"


def _source_run(db, repo, *, issue=None) -> AgentRun:
    run = AgentRun(status="completed", runtime="coding_agent", repository_id=repo.id,
                   issue_id=(issue.id if issue else None), outcome="built the feature",
                   error_count=1, tool_call_count=4, turn_count=6)
    db.add(run); db.flush()
    db.add(AgentTraceEvent(run_id=run.id, seq=0, type="error", is_error=True,
                           error_type="nonzero_exit", preview="npm run build failed: missing tsconfig"))
    db.add(AgentTraceEvent(run_id=run.id, seq=1, type="tool_use", tool_name="Bash", preview="npm run build"))
    db.flush()
    return run


# ── ReflectionEngine ─────────────────────────────────────────────────────────────

def test_reflect_drafts_proposed_lessons(db, repo, make_spec_doc, monkeypatch):
    from app.services import run_engine, run_stream
    from app.services import llm as llm_mod

    monkeypatch.setattr("app.services.ai_stage_resolver.effective_creds_for_repository",
                        lambda _db, repository, stage: _Creds())
    monkeypatch.setattr(run_stream, "publish", lambda *a, **k: None)

    def fake_stream(system, user, **kw):
        assert "npm run build failed" in user            # trace digest is fed in
        kw.get("on_delta") and kw["on_delta"]("thinking", "reviewing the failure ")
        return '```json\n[{"lesson":"Commit a tsconfig.json before building","trigger":"when using nextjs","scope_kind":"stack","scope_value":"nextjs"}]\n```'
    monkeypatch.setattr(llm_mod, "stream_llm", fake_stream)

    src = _source_run(db, repo)
    reflect = AgentRun(status="running", runtime="reflect", repository_id=repo.id,
                       engine_input={"source_run_id": str(src.id)})
    db.add(reflect); db.flush()

    outcome = run_engine.resolve_engine("reflect").execute(db, reflect)
    assert outcome.status == "completed" and outcome.detail["lessons_proposed"] == 1

    rows = db.query(RunLesson).filter(RunLesson.repository_id == repo.id).all()
    assert len(rows) == 1
    l = rows[0]
    assert l.status == "proposed" and l.scope_kind == "stack" and l.scope_value == "nextjs"
    assert l.source_run_id == src.id and "tsconfig" in l.lesson


def test_reflect_empty_when_nothing_reusable(db, repo, monkeypatch):
    from app.services import run_engine, run_stream
    from app.services import llm as llm_mod
    monkeypatch.setattr("app.services.ai_stage_resolver.effective_creds_for_repository",
                        lambda _db, r, stage: _Creds())
    monkeypatch.setattr(run_stream, "publish", lambda *a, **k: None)
    monkeypatch.setattr(llm_mod, "stream_llm", lambda s, u, **k: "[]")

    src = _source_run(db, repo)
    reflect = AgentRun(status="running", runtime="reflect", repository_id=repo.id,
                       engine_input={"source_run_id": str(src.id)})
    db.add(reflect); db.flush()
    outcome = run_engine.resolve_engine("reflect").execute(db, reflect)
    assert outcome.detail["lessons_proposed"] == 0
    assert db.query(RunLesson).filter(RunLesson.repository_id == repo.id).count() == 0


def test_reflect_without_source_fails(db):
    from app.services import run_engine
    reflect = AgentRun(status="running", runtime="reflect", engine_input={})
    db.add(reflect); db.flush()
    outcome = run_engine.resolve_engine("reflect").execute(db, reflect)
    assert outcome.status == "failed" and "source_run_id" in outcome.outcome


# ── auto-trigger on close ────────────────────────────────────────────────────────

@pytest.fixture()
def spy_dispatch(monkeypatch):
    from app.tasks import agent_tasks
    calls = []
    monkeypatch.setattr(agent_tasks.execute_agent_run, "delay", lambda *a, **k: calls.append(a))
    return calls


def test_trigger_off_by_default(db, repo, make_issue, spy_dispatch, monkeypatch):
    from app.core.config import settings
    from app.tasks.agent_tasks import _maybe_trigger_reflection
    monkeypatch.setattr(settings, "REFLECTION_ENABLED", False)
    run = _source_run(db, repo, issue=make_issue())
    _maybe_trigger_reflection(db, run)
    assert not spy_dispatch
    assert db.query(AgentRun).filter(AgentRun.runtime == "reflect").count() == 0


def test_trigger_spawns_reflect_run(db, repo, make_issue, spy_dispatch, monkeypatch):
    from app.core.config import settings
    from app.tasks.agent_tasks import _maybe_trigger_reflection
    monkeypatch.setattr(settings, "REFLECTION_ENABLED", True)
    run = _source_run(db, repo, issue=make_issue())
    _maybe_trigger_reflection(db, run)
    reflect = db.query(AgentRun).filter(AgentRun.runtime == "reflect").one()
    assert reflect.engine_input["source_run_id"] == str(run.id)
    assert spy_dispatch == [(str(reflect.id),)]


def test_trigger_skips_reflect_and_unbound_runs(db, repo, spy_dispatch, monkeypatch):
    from app.core.config import settings
    from app.tasks.agent_tasks import _maybe_trigger_reflection
    monkeypatch.setattr(settings, "REFLECTION_ENABLED", True)
    # a reflect run must never reflect on itself
    _maybe_trigger_reflection(db, AgentRun(status="completed", runtime="reflect", repository_id=repo.id, issue_id=None))
    # a run with no bound issue is not a "major task"
    _maybe_trigger_reflection(db, _source_run(db, repo, issue=None))
    assert not spy_dispatch


# ── review API (human-gated promote/dismiss) ─────────────────────────────────────

def test_list_and_promote_lesson(client, db, owner, repo):
    lesson = RunLesson(repository_id=repo.id, lesson="Run tests before handoff", scope_kind="repo",
                       status="proposed")
    db.add(lesson); db.commit()

    r = client.get(f"/api/v1/repos/{owner.username}/{repo.name}/lessons?status=proposed")
    assert r.status_code == 200 and any(x["id"] == str(lesson.id) for x in r.json())

    r = client.post(f"/api/v1/repos/{owner.username}/{repo.name}/lessons/{lesson.id}/promote")
    assert r.status_code == 200 and r.json()["status"] == "promoted"
    db.refresh(lesson)
    assert lesson.status == "promoted" and lesson.reviewed_by_id == owner.id


def test_require_human_blocks_agents():
    from fastapi import HTTPException
    from app.api.reflection import _require_human
    _require_human(type("U", (), {"user_type": "human"})())            # ok
    with pytest.raises(HTTPException):
        _require_human(type("U", (), {"user_type": "agent"})())
