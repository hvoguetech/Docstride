"""POST /api/v1/runs/agent — launch + stream a coding agent.

The task's ``.delay`` is spied (not run) so the request path is tested without invoking
the model or a non-sandboxed worker session; stream_run itself is covered by
test_coding_agent_stream.py.
"""

from __future__ import annotations

import pytest

from app.core.config import settings
from app.models.agent_trace import AgentRun


@pytest.fixture()
def spy_delay(monkeypatch):
    """Replace the celery task's .delay with a spy that records its args."""
    from app.tasks import agent_tasks
    calls = []
    monkeypatch.setattr(agent_tasks.run_coding_agent, "delay",
                        lambda *a, **k: calls.append((a, k)))
    return calls


@pytest.fixture()
def enabled(monkeypatch):
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(settings, "CODING_AGENT_ENABLED", True)


def test_launch_opens_run_and_enqueues(client, db, enabled, spy_delay, tmp_path):
    resp = client.post("/api/v1/runs/agent", json={
        "prompt": "summarize the repo",
        "workdir": str(tmp_path),
    })
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "running"
    assert body["stream_url"] == f"/api/v1/runs/{body['run_id']}/stream"

    # a run row exists and the task was enqueued with its id + prompt + workdir
    run = db.query(AgentRun).filter(AgentRun.id == body["run_id"]).first()
    assert run is not None and run.agent_name == "coding-agent"
    assert len(spy_delay) == 1
    (args, kwargs) = spy_delay[0]
    assert args[0] == body["run_id"] and args[1] == "summarize the repo" and args[2] == str(tmp_path)
    assert kwargs["allow_write"] is False and kwargs["allow_bash"] is False


def test_disabled_without_key_returns_400(client, db, monkeypatch, spy_delay, tmp_path):
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", None)
    resp = client.post("/api/v1/runs/agent", json={"prompt": "x", "workdir": str(tmp_path)})
    assert resp.status_code == 400
    assert not spy_delay  # nothing enqueued


def test_exec_gated_off_by_default(client, db, enabled, spy_delay, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "CODING_AGENT_ALLOW_EXEC", False)
    resp = client.post("/api/v1/runs/agent", json={
        "prompt": "edit files", "workdir": str(tmp_path), "allow_bash": True,
    })
    assert resp.status_code == 403
    assert not spy_delay


def test_exec_allowed_when_opted_in(client, db, enabled, spy_delay, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "CODING_AGENT_ALLOW_EXEC", True)
    resp = client.post("/api/v1/runs/agent", json={
        "prompt": "edit files", "workdir": str(tmp_path),
        "allow_write": True, "allow_bash": True,
    })
    assert resp.status_code == 200, resp.text
    assert len(spy_delay) == 1
    assert spy_delay[0][1]["allow_bash"] is True


def test_bad_workdir_returns_400(client, db, enabled, spy_delay):
    resp = client.post("/api/v1/runs/agent", json={
        "prompt": "x", "workdir": "/no/such/dir/xyz",
    })
    assert resp.status_code == 400
    assert not spy_delay
