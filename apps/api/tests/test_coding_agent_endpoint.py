"""POST /api/v1/runs/agent — launch + stream a coding agent against a repo checkout.

The task's ``.delay`` is spied (not run) so the request path is tested without invoking
the model or a non-sandboxed worker session, and ``resolve_repo_workdir`` is mocked so no
real checkout is needed. stream_run itself is covered by test_coding_agent_stream.py.
"""

from __future__ import annotations

import pytest

from app.core.config import settings
from app.models.agent_trace import AgentRun
from app.services import coding_agent_runner


@pytest.fixture()
def spy_delay(monkeypatch):
    """Replace the celery task's .delay with a spy that records its args."""
    from app.tasks import agent_tasks
    calls = []
    monkeypatch.setattr(agent_tasks.run_coding_agent, "delay",
                        lambda *a, **k: calls.append((a, k)))
    return calls


@pytest.fixture()
def workdir(monkeypatch, tmp_path):
    """Point repo→checkout resolution at a temp dir (no real clone needed)."""
    monkeypatch.setattr(coding_agent_runner, "resolve_repo_workdir",
                        lambda owner, repo: str(tmp_path))
    return str(tmp_path)


@pytest.fixture()
def enabled(monkeypatch):
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(settings, "CODING_AGENT_ENABLED", True)


def _post(client, owner, repo, **extra):
    return client.post("/api/v1/runs/agent",
                       json={"prompt": "summarize the repo",
                             "owner": owner.username, "repo": repo.name, **extra})


def test_launch_opens_run_and_enqueues(client, db, owner, repo, enabled, workdir, spy_delay):
    resp = _post(client, owner, repo)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "running"
    assert body["stream_url"] == f"/api/v1/runs/{body['run_id']}/stream"

    run = db.query(AgentRun).filter(AgentRun.id == body["run_id"]).first()
    assert run is not None and run.agent_name == "coding-agent"
    assert run.repository_id == repo.id            # bound to the repo via autobind

    assert len(spy_delay) == 1
    (args, kwargs) = spy_delay[0]
    assert args[0] == body["run_id"] and args[1] == "summarize the repo" and args[2] == workdir
    assert kwargs["allow_write"] is False and kwargs["allow_bash"] is False


def test_disabled_without_key_returns_400(client, db, owner, repo, workdir, spy_delay, monkeypatch):
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", None)
    resp = _post(client, owner, repo)
    assert resp.status_code == 400
    assert not spy_delay


def test_exec_gated_off_by_default(client, db, owner, repo, enabled, workdir, spy_delay, monkeypatch):
    monkeypatch.setattr(settings, "CODING_AGENT_ALLOW_EXEC", False)
    resp = _post(client, owner, repo, allow_bash=True)
    assert resp.status_code == 403
    assert not spy_delay


def test_exec_allowed_when_opted_in(client, db, owner, repo, enabled, workdir, spy_delay, monkeypatch):
    monkeypatch.setattr(settings, "CODING_AGENT_ALLOW_EXEC", True)
    resp = _post(client, owner, repo, allow_write=True, allow_bash=True)
    assert resp.status_code == 200, resp.text
    assert len(spy_delay) == 1
    assert spy_delay[0][1]["allow_bash"] is True


def test_unknown_repo_returns_404(client, db, owner, enabled, workdir, spy_delay):
    resp = client.post("/api/v1/runs/agent",
                       json={"prompt": "x", "owner": owner.username, "repo": "no-such-repo"})
    assert resp.status_code == 404
    assert not spy_delay


def test_no_checkout_returns_400(client, db, owner, repo, enabled, spy_delay, monkeypatch):
    # No workdir fixture → resolver falls back to real logic; force "no checkout".
    monkeypatch.setattr(coding_agent_runner, "resolve_repo_workdir", lambda owner, repo: None)
    resp = _post(client, owner, repo)
    assert resp.status_code == 400
    assert "no local checkout" in resp.json()["detail"]
    assert not spy_delay
