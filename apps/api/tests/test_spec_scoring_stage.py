"""Spec scorer resolves its key/model via per-stage config (epic #356).

Formerly in test_workspace_llm.py (the superseded per-provider WorkspaceLLMConfig); the
scorer now resolves the 'spec_scoring' stage through ai_stage_resolver.effective_creds."""

import json

from app.core.config import settings
from app.core.crypto import encrypt_secret
from app.models.document import DocumentRevision
from app.models.spec_quality_score import SpecQualityScore, SPEC_QUALITY_ATTRIBUTES
from app.models.ai_stage import AIStageConfig
from app.services import spec_scoring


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
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "env-key", raising=False)
    monkeypatch.setattr(settings, "SPEC_SCORING_ENABLED", True, raising=False)
    repo.workspace_id = support_ws.id
    db.add(AIStageConfig(workspace_id=support_ws.id, stage="spec_scoring",
                         api_key_enc=encrypt_secret("ws-key")))
    db.flush()

    captured = {}
    def fake_llm(system, user, model=None, api_key=None, **kw):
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
