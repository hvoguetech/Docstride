"""Execution routing (atlas #259) — decide E2B autonomous vs Freestyle interactive, and launch."""

from __future__ import annotations

import pytest

from app.services import execution_router as er


class _Repo:
    github_url = None
    execution_mode = None


@pytest.fixture()
def preview_on(monkeypatch):
    from app.services import preview_provisioning
    monkeypatch.setattr(preview_provisioning, "is_enabled", lambda: True)


# ── decision priority ────────────────────────────────────────────────────────────

def test_override_wins(preview_on):
    assert er.resolve_execution_route(_Repo(), override="preview") == er.ROUTE_INTERACTIVE
    assert er.resolve_execution_route(_Repo(), override="coding_agent", intent="interactive") == er.ROUTE_AUTONOMOUS


def test_intent_maps(preview_on):
    assert er.resolve_execution_route(_Repo(), intent="interactive") == er.ROUTE_INTERACTIVE
    assert er.resolve_execution_route(_Repo(), intent="build_app") == er.ROUTE_INTERACTIVE
    assert er.resolve_execution_route(_Repo(), intent="task") == er.ROUTE_AUTONOMOUS


def test_repo_default(preview_on):
    r = _Repo(); r.execution_mode = "interactive"
    assert er.resolve_execution_route(r) == er.ROUTE_INTERACTIVE


def test_default_is_interactive_when_configured(preview_on):
    assert er.resolve_execution_route(_Repo()) == er.ROUTE_INTERACTIVE


def test_default_falls_back_to_autonomous_when_preview_unconfigured(monkeypatch):
    from app.services import preview_provisioning
    monkeypatch.setattr(preview_provisioning, "is_enabled", lambda: False)
    assert er.resolve_execution_route(_Repo()) == er.ROUTE_AUTONOMOUS


def test_preview_guard_falls_back_when_unconfigured(monkeypatch):
    from app.services import preview_provisioning
    monkeypatch.setattr(preview_provisioning, "is_enabled", lambda: False)
    # interactive requested every which way, but the route isn't configured → autonomous.
    assert er.resolve_execution_route(_Repo(), intent="interactive") == er.ROUTE_AUTONOMOUS
    assert er.resolve_execution_route(_Repo(), override="preview") == er.ROUTE_AUTONOMOUS


# ── launch_routed dispatches to the right launcher ───────────────────────────────

def test_launch_routed_interactive(db, repo, preview_on, monkeypatch):
    from app.services import coding_delegation, preview_provisioning
    from app.models.agent_trace import AgentRun
    fake = AgentRun(status="running", runtime="preview", repository_id=repo.id)
    db.add(fake); db.flush()
    called = {}

    def fake_preview(_db, **kw):
        called["preview"] = kw
        return fake

    def fake_coding(_db, **kw):
        called["coding"] = kw
        return fake

    monkeypatch.setattr(preview_provisioning, "launch_preview", fake_preview)
    monkeypatch.setattr(coding_delegation, "launch_coding_graph", fake_coding)
    out = er.launch_routed(db, repository=repo, prompt="build a todo app", intent="interactive")
    assert out["route"] == er.ROUTE_INTERACTIVE and "preview" in called and "coding" not in called


def test_launch_routed_autonomous(db, repo, monkeypatch):
    from app.services import coding_delegation
    from app.models.agent_trace import AgentRun
    fake = AgentRun(status="running", runtime="langgraph", repository_id=repo.id)
    db.add(fake); db.flush()
    called = {}

    def fake_coding(_db, **kw):
        called["coding"] = kw
        return fake

    monkeypatch.setattr(coding_delegation, "launch_coding_graph", fake_coding)
    out = er.launch_routed(db, repository=repo, prompt="implement task", intent="task")
    assert out["route"] == er.ROUTE_AUTONOMOUS and "coding" in called


# ── /studio/build wires the router ───────────────────────────────────────────────

def test_build_endpoint(client, owner, repo, monkeypatch):
    monkeypatch.setattr(er, "launch_routed",
                        lambda db, **kw: {"route": "coding_agent", "run_id": "r-1"})
    r = client.post("/api/v1/studio/build",
                    json={"owner": owner.username, "repo": repo.name, "prompt": "do it"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["route"] == "coding_agent" and body["stream_url"] == "/api/v1/runs/r-1/stream"
