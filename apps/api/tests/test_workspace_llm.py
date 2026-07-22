"""Per-workspace Anthropic key (bead mlc): resolver precedence (workspace BYO → env
fallback), the scorer using the workspace key, and owner-only masked credential endpoints."""

import json

import pytest

from app.core.config import settings
from app.core.crypto import encrypt_secret
from app.models.document import DocumentRevision
from app.models.spec_quality_score import SpecQualityScore, SPEC_QUALITY_ATTRIBUTES
from app.models.workspace_llm import WorkspaceLLMConfig
from app.models.ai_stage import AIStageConfig
from app.services import workspace_llm, spec_scoring


# ── resolver ──────────────────────────────────────────────────────────────────

def test_resolve_env_fallback_when_no_config(db, repo, monkeypatch):
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "env-key", raising=False)
    creds = workspace_llm.resolve_for_repository(db, repo)
    assert creds.api_key == "env-key" and creds.source == "platform"


def test_resolve_workspace_key_overrides_env(db, repo, support_ws, monkeypatch):
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "env-key", raising=False)
    repo.workspace_id = support_ws.id
    db.add(WorkspaceLLMConfig(workspace_id=support_ws.id,
                              anthropic_api_key_enc=encrypt_secret("ws-key"),
                              anthropic_model="claude-sonnet-4-6"))
    db.flush()
    creds = workspace_llm.resolve_for_repository(db, repo)
    assert creds.api_key == "ws-key" and creds.source == "workspace"
    assert creds.model == "claude-sonnet-4-6"


def test_resolve_none_when_no_key_anywhere(db, repo, monkeypatch):
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", None, raising=False)
    creds = workspace_llm.resolve_for_repository(db, repo)
    assert creds.api_key is None and creds.source == "none" and creds.enabled is False


# ── scorer uses the resolved key ───────────────────────────────────────────────

def _doc(db, make_spec_doc):
    doc = make_spec_doc()
    rev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    rev.content_text = "The login flow MUST validate the OTP within 30 seconds."
    db.flush()
    return doc


def _canned():
    return json.dumps({a: {"score": 50, "rationale": "r",
                           "source_span": "validate the OTP within 30 seconds"}
                       for a in SPEC_QUALITY_ATTRIBUTES})


def test_scorer_uses_per_stage_key_over_env(db, repo, support_ws, make_spec_doc, monkeypatch):
    # Per-stage config (epic #356) now drives the scorer — it wins over the platform env key
    # via effective_creds (WorkspaceLLMConfig is superseded for resolution).
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "env-key", raising=False)
    monkeypatch.setattr(settings, "SPEC_SCORING_ENABLED", True, raising=False)
    repo.workspace_id = support_ws.id
    db.add(AIStageConfig(workspace_id=support_ws.id, stage="spec_scoring",
                         api_key_enc=encrypt_secret("ws-key")))
    db.flush()

    captured = {}
    def fake_llm(system, user, model=None, api_key=None):
        captured["api_key"] = api_key
        return _canned()
    monkeypatch.setattr(spec_scoring, "call_llm", fake_llm)

    spec_scoring.score_document(db, _doc(db, make_spec_doc))
    assert captured["api_key"] == "ws-key"   # per-stage config won over env-key


def test_scorer_noops_when_no_key(db, repo, make_spec_doc, monkeypatch):
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", None, raising=False)
    monkeypatch.setattr(settings, "SPEC_SCORING_ENABLED", True, raising=False)
    called = {"n": 0}
    monkeypatch.setattr(spec_scoring, "call_llm",
                        lambda *a, **k: called.__setitem__("n", called["n"] + 1) or _canned())
    summary = spec_scoring.score_document(db, _doc(db, make_spec_doc))
    assert summary["scored"] == 0 and called["n"] == 0   # gated before any LLM call


# ── endpoints (workspace owner only) ───────────────────────────────────────────

def _base(ws):
    return f"/api/v1/workspaces/{ws.slug}/llm"


def test_set_and_get_credentials_masked(client, owner, support_ws, monkeypatch):
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "env-key", raising=False)
    resp = client.put(_base(support_ws), json={"anthropic_api_key": "sk-ant-123", "anthropic_model": "claude-opus-4-8"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["has_anthropic_key"] is True
    assert body["using_workspace_key"] is True
    assert body["anthropic_model"] == "claude-opus-4-8"
    assert "sk-ant-123" not in json.dumps(body)   # key never returned

    got = client.get(_base(support_ws)).json()
    assert got["has_anthropic_key"] is True and got["platform_key_available"] is True


def test_clear_credentials_falls_back(client, owner, support_ws):
    client.put(_base(support_ws), json={"anthropic_api_key": "sk-ant-123"})
    assert client.get(_base(support_ws)).json()["has_anthropic_key"] is True
    assert client.delete(_base(support_ws)).status_code == 204
    assert client.get(_base(support_ws)).json()["has_anthropic_key"] is False


def test_non_owner_forbidden(client, owner, support_ws, make_user):
    client.set_user(make_user(user_type="human"))
    assert client.put(_base(support_ws), json={"anthropic_api_key": "x"}).status_code == 403
    assert client.get(_base(support_ws)).status_code == 403
