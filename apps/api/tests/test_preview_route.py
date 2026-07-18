"""Freestyle + Neon preview route (atlas #259) — provisioning orchestration + PreviewEngine.

Offline: the Neon + Freestyle HTTP clients are patched, so we test the wiring (Neon DB creds →
Freestyle env, rollback, teardown, engine outcome) without real API keys. Disabled-by-default is
verified too — with no keys the route is a clean no-op.
"""

from __future__ import annotations

import pytest

from app.models.agent_trace import AgentRun


def _enable(monkeypatch):
    from app.services import freestyle_client, neon_client
    monkeypatch.setattr(neon_client, "is_enabled", lambda: True)
    monkeypatch.setattr(freestyle_client, "is_enabled", lambda: True)


# ── disabled by default ──────────────────────────────────────────────────────────

def test_disabled_without_config(db, repo):
    from app.services import preview_provisioning
    out = preview_provisioning.provision_preview(db, repo, spec_name="x")
    assert out["enabled"] is False and "not configured" in out["reason"]


def test_engine_fails_soft_when_disabled(db, repo):
    from app.services import run_engine
    run = AgentRun(status="running", runtime="preview", repository_id=repo.id, engine_input={})
    db.add(run); db.flush()
    out = run_engine.resolve_engine("preview").execute(db, run)
    assert out.status == "failed" and "not configured" in out.outcome


# ── provisioning wiring ──────────────────────────────────────────────────────────

def test_provision_wires_neon_creds_into_freestyle(db, repo, monkeypatch):
    from app.services import freestyle_client, neon_client, preview_provisioning
    _enable(monkeypatch)
    repo.github_url = "https://github.com/acme/app"

    monkeypatch.setattr(neon_client, "provision_branch",
                        lambda name: {"branch_id": "b1", "connection_uri": "postgres://neon/db"})
    seen = {}
    monkeypatch.setattr(freestyle_client, "create_preview",
                        lambda **kw: (seen.update(kw) or {"env_id": "e1", "preview_url": "https://p.dev"}))

    out = preview_provisioning.provision_preview(db, repo, spec_name="slack", run_id="r1")
    assert out["preview_url"] == "https://p.dev"
    assert out["neon_branch_id"] == "b1" and out["freestyle_env_id"] == "e1"
    # the Neon DB is injected into the Freestyle env
    assert seen["env"]["DATABASE_URL"] == "postgres://neon/db" and seen["repo_url"] == "https://github.com/acme/app"


def test_provision_rolls_back_branch_when_env_fails(db, repo, monkeypatch):
    from app.services import freestyle_client, neon_client, preview_provisioning
    _enable(monkeypatch)
    repo.github_url = "https://github.com/acme/app"
    monkeypatch.setattr(neon_client, "provision_branch",
                        lambda name: {"branch_id": "b1", "connection_uri": "postgres://x"})
    monkeypatch.setattr(freestyle_client, "create_preview", lambda **kw: None)   # env fails
    deleted = []
    monkeypatch.setattr(neon_client, "delete_branch", lambda bid: deleted.append(bid) or True)

    out = preview_provisioning.provision_preview(db, repo, spec_name="s")
    assert "Freestyle" in out["reason"] and deleted == ["b1"]     # branch not leaked


def test_teardown_destroys_both(monkeypatch):
    from app.services import freestyle_client, neon_client, preview_provisioning
    calls = []
    monkeypatch.setattr(freestyle_client, "teardown", lambda e: calls.append(("fs", e)) or True)
    monkeypatch.setattr(neon_client, "delete_branch", lambda b: calls.append(("neon", b)) or True)
    preview_provisioning.teardown_preview({"freestyle_env_id": "e1", "neon_branch_id": "b1"})
    assert calls == [("fs", "e1"), ("neon", "b1")]


def test_engine_returns_preview_url(db, repo, monkeypatch):
    from app.services import preview_provisioning, run_engine
    monkeypatch.setattr(preview_provisioning, "provision_preview",
                        lambda *a, **k: {"enabled": True, "preview_url": "https://p.dev",
                                         "neon_branch_id": "b1", "freestyle_env_id": "e1"})
    run = AgentRun(status="running", runtime="preview", repository_id=repo.id, engine_input={"spec_name": "s"})
    db.add(run); db.flush()
    out = run_engine.resolve_engine("preview").execute(db, run)
    assert out.status == "completed" and "https://p.dev" in out.outcome
    assert run.engine_input["freestyle_env_id"] == "e1"     # handle persisted for promote/teardown


# ── spec-as-build-brief + living-spec sync + promote gate ────────────────────────

def test_engine_passes_spec_as_brief(db, repo, make_spec_doc, monkeypatch):
    from app.services import freestyle_client, neon_client, run_engine
    _enable(monkeypatch)
    repo.github_url = "https://github.com/acme/app"
    doc = make_spec_doc()
    # give the spec doc real content
    from app.models.document import DocumentRevision
    rev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    rev.content_text = "# Todo app\nBuild a todo list."
    db.flush()

    monkeypatch.setattr(neon_client, "provision_branch",
                        lambda name: {"branch_id": "b1", "connection_uri": "postgres://x"})
    seen = {}
    monkeypatch.setattr(freestyle_client, "create_preview",
                        lambda **kw: (seen.update(kw) or {"env_id": "e1", "preview_url": "https://p.dev"}))

    run = AgentRun(status="running", runtime="preview", repository_id=repo.id,
                   engine_input={"document_id": str(doc.id)})
    db.add(run); db.flush()
    run_engine.resolve_engine("preview").execute(db, run)
    assert seen["brief"] == "# Todo app\nBuild a todo list."      # spec handed to the builder


def test_sync_writes_living_spec_revision(db, make_spec_doc, owner):
    from app.services import spec_sync
    from app.models.document import DocumentRevision
    doc = make_spec_doc()
    rev = spec_sync.sync_spec(db, doc, "# Built\nWhat shipped.", editor_id=owner.id)
    db.commit(); db.refresh(doc)
    assert doc.current_revision_id == rev.id
    saved = db.query(DocumentRevision).filter(DocumentRevision.id == rev.id).first()
    assert saved.content_text == "# Built\nWhat shipped." and saved.content_json["format"] == "markdown"


def test_sync_endpoint_updates_spec(client, db, repo, make_spec_doc):
    doc = make_spec_doc()
    run = AgentRun(status="completed", runtime="preview", repository_id=repo.id,
                   engine_input={"document_id": str(doc.id)})
    db.add(run); db.commit()
    r = client.post(f"/api/v1/studio/preview/{run.id}/sync",
                    json={"content": "# Synced spec"})
    assert r.status_code == 200, r.text
    db.refresh(doc)
    from app.models.document import DocumentRevision
    cur = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    assert cur.content_text == "# Synced spec"


def test_promote_is_human_gated_and_pushes(client, db, repo, monkeypatch):
    from app.services import freestyle_client
    run = AgentRun(status="completed", runtime="preview", repository_id=repo.id,
                   engine_input={"freestyle_env_id": "e1"})
    db.add(run); db.commit()
    monkeypatch.setattr(freestyle_client, "promote",
                        lambda env_id, **kw: {"branch": kw["branch"], "pr_url": "https://gh/pr/1"})
    r = client.post(f"/api/v1/studio/preview/{run.id}/promote", json={"branch": "feat/x"})
    assert r.status_code == 200, r.text
    assert r.json()["pr_url"] == "https://gh/pr/1"


def test_promote_requires_human():
    from fastapi import HTTPException
    from app.api.preview import _require_human
    _require_human(type("U", (), {"user_type": "human"})())
    with pytest.raises(HTTPException):
        _require_human(type("U", (), {"user_type": "agent"})())
