"""Coding-agent → run-stream bridge.

Two layers:
- pure ``map_agent_event`` (no DB): agent on_event → trace-event field dicts.
- ``stream_run`` end-to-end (db-backed): mocked _chat drives the loop against a temp dir;
  we subscribe to run_stream, run the agent, and assert both the persisted AgentTraceEvent
  rows and the live SSE frames (including the run_completed control frame).
"""

from __future__ import annotations

import pytest

from app.core.config import settings
from app.models.agent_trace import AgentRun, AgentTraceEvent
from app.agent import AgentConfig, ToolCall
from app.agent import agent as agent_mod
from app.services import coding_agent_runner as runner
from app.services import run_stream


# ── pure mapping (no DB, always runs) ─────────────────────────────────────────
def test_map_text_event():
    rows = runner.map_agent_event("text", "thinking about it")
    assert rows == [{"type": "message", "role": "assistant", "preview": "thinking about it"}]


def test_map_empty_text_is_dropped():
    assert runner.map_agent_event("text", "   ") == []


def test_map_tool_event_splits_into_use_and_result():
    call = ToolCall(name="read_file", input={"path": "a.py"}, output="line1\nline2", is_error=False)
    rows = runner.map_agent_event("tool", call)
    assert [r["type"] for r in rows] == ["tool_use", "tool_result"]
    assert rows[0]["tool_name"] == "read_file"
    assert rows[0]["payload"] == {"path": "a.py"}
    assert rows[0]["preview"] == "path=a.py"
    assert rows[1]["role"] == "tool"
    assert rows[1]["preview"] == "line1\nline2"
    assert rows[1]["is_error"] is False


def test_map_tool_error_carries_is_error():
    call = ToolCall(name="run_bash", input={"command": "false"}, output="boom", is_error=True)
    rows = runner.map_agent_event("tool", call)
    assert rows[1]["type"] == "tool_result" and rows[1]["is_error"] is True


def test_map_result_event_is_not_a_row():
    assert runner.map_agent_event("result", "final summary") == []


# ── end-to-end streaming (db-backed) ──────────────────────────────────────────
@pytest.fixture()
def enabled(monkeypatch):
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(settings, "CODING_AGENT_ENABLED", True)


def _resp(text="", tool_uses=None, stop_reason=None):
    return {"text": text, "tool_uses": tool_uses or [],
            "stop_reason": stop_reason or ("tool_use" if tool_uses else "end_turn")}


def _drain(queue):
    frames = []
    while True:
        try:
            frames.append(queue.get_nowait())
        except Exception:
            break
    return frames


def test_stream_run_persists_rows_and_publishes_frames(db, enabled, monkeypatch, tmp_path):
    (tmp_path / "hello.txt").write_text("the answer is 42\n")

    # Script the model: read the file, then answer.
    replies = [
        _resp(tool_uses=[{"id": "t1", "name": "read_file", "input": {"path": "hello.txt"}}]),
        _resp(text="It says the answer is 42.", stop_reason="end_turn"),
    ]
    monkeypatch.setattr(agent_mod, "_chat",
                        lambda *a, **k: replies.pop(0))

    run = AgentRun(agent_name="coding-agent", model="test", status="running")
    db.add(run)
    db.flush()

    queue = run_stream.subscribe(str(run.id))
    try:
        result = runner.stream_run(
            db, run=run, prompt="what does hello.txt say?",
            config=AgentConfig(workdir=str(tmp_path)), close=True,
        )
    finally:
        frames = _drain(queue)
        run_stream.unsubscribe(str(run.id), queue)

    assert "42" in result.text

    # Persisted trace rows, in order: kickoff msg, tool_use, tool_result, assistant msg.
    rows = (db.query(AgentTraceEvent)
            .filter(AgentTraceEvent.run_id == run.id)
            .order_by(AgentTraceEvent.seq).all())
    types = [(r.type, r.role) for r in rows]
    assert types == [
        ("message", "user"),        # kickoff
        ("tool_use", "assistant"),
        ("tool_result", "tool"),
        ("message", "assistant"),   # final answer
    ]
    assert rows[0].message_subtype == "kickoff"
    assert rows[2].preview and "the answer is 42" in rows[2].preview
    assert rows[-1].preview and "42" in rows[-1].preview

    # Run closed with the answer as its outcome.
    assert run.status == "completed"
    assert run.outcome and "42" in run.outcome

    # Live frames: one per row (source=live) + the run_completed control frame.
    live = [f for f in frames if f.get("source") == "live"]
    assert [f["type"] for f in live] == ["message", "tool_use", "tool_result", "message"]
    assert all("id" in f and "seq" in f for f in live)          # frontend keys on these
    assert any(f.get("type") == "run_completed" for f in frames)


def test_stream_run_records_error_and_fails_run(db, enabled, monkeypatch, tmp_path):
    def boom(*a, **k):
        raise RuntimeError("model exploded")
    monkeypatch.setattr(agent_mod, "_chat", boom)

    run = AgentRun(agent_name="coding-agent", model="test", status="running")
    db.add(run)
    db.flush()

    with pytest.raises(RuntimeError):
        runner.stream_run(db, run=run, prompt="do a thing",
                          config=AgentConfig(workdir=str(tmp_path)))

    rows = db.query(AgentTraceEvent).filter(AgentTraceEvent.run_id == run.id).all()
    assert any(r.type == "error" and r.is_error for r in rows)
    assert run.status == "failed"
