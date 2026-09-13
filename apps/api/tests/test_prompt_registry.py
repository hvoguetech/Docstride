"""Prompt registry (bead 6sk, docs/prompt-registry-plan.md): scoped resolution, versioned
human-only/owner-only publishing, and prompt provenance stamped on spec scores."""

import json

import pytest

from app.core.config import settings
from app.models.document import DocumentRevision
from app.models.prompt_template import PromptTemplate
from app.models.spec_quality_score import SpecQualityScore, SPEC_QUALITY_ATTRIBUTES
from app.services import prompt_registry, spec_scoring

KEY = "spec.scoring"


# ── resolver ──────────────────────────────────────────────────────────────────

def test_resolve_falls_back_to_code_default(db, repo):
    r = prompt_registry.resolve(db, KEY, repo)
    assert r.scope == "code"
    assert r.version == 0
    assert r.system == prompt_registry.DEFAULTS[KEY]["system_text"]


def test_repo_override_wins(db, repo):
    prompt_registry.publish(
        db, key=KEY, scope_type="repository", repository_id=repo.id,
        system_text="REPO SYSTEM", user_preamble="repo pre", created_by_id=repo.owner_id,
    )
    r = prompt_registry.resolve(db, KEY, repo)
    assert r.scope == "repository"
    assert r.system == "REPO SYSTEM"
    assert r.version == 1


def test_repo_override_beats_workspace(db, repo, support_ws):
    repo.workspace_id = support_ws.id
    db.flush()
    prompt_registry.publish(
        db, key=KEY, scope_type="workspace", workspace_id=support_ws.id,
        system_text="WS SYSTEM", user_preamble=None, created_by_id=repo.owner_id,
    )
    # workspace-only so far → resolve picks workspace
    assert prompt_registry.resolve(db, KEY, repo).scope == "workspace"
    # now add a repo override → it wins
    prompt_registry.publish(
        db, key=KEY, scope_type="repository", repository_id=repo.id,
        system_text="REPO SYSTEM", user_preamble=None, created_by_id=repo.owner_id,
    )
    assert prompt_registry.resolve(db, KEY, repo).scope == "repository"


def test_publish_versions_and_deactivates_prior(db, repo):
    prompt_registry.publish(db, key=KEY, scope_type="repository", repository_id=repo.id,
                            system_text="v1", user_preamble=None, created_by_id=repo.owner_id)
    prompt_registry.publish(db, key=KEY, scope_type="repository", repository_id=repo.id,
                            system_text="v2", user_preamble=None, created_by_id=repo.owner_id)
    rows = prompt_registry.history(db, KEY, "repository", repository_id=repo.id)
    assert [r.version for r in rows] == [2, 1]
    active = [r for r in rows if r.is_active]
    assert len(active) == 1 and active[0].version == 2
    assert prompt_registry.resolve(db, KEY, repo).system == "v2"


def test_clear_override_falls_back(db, repo):
    prompt_registry.publish(db, key=KEY, scope_type="repository", repository_id=repo.id,
                            system_text="REPO", user_preamble=None, created_by_id=repo.owner_id)
    assert prompt_registry.resolve(db, KEY, repo).scope == "repository"
    prompt_registry.clear_override(db, key=KEY, scope_type="repository", repository_id=repo.id)
    assert prompt_registry.resolve(db, KEY, repo).scope == "code"


def test_publish_unknown_key_raises(db, repo):
    with pytest.raises(KeyError):
        prompt_registry.publish(db, key="does.not.exist", scope_type="repository",
                                repository_id=repo.id, system_text="x", user_preamble=None,
                                created_by_id=repo.owner_id)


# ── provenance: scores stamp the resolved prompt ───────────────────────────────

def _enable(monkeypatch):
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "k", raising=False)
    monkeypatch.setattr(settings, "SPEC_EXTRACTION_ENABLED", True, raising=False)
    monkeypatch.setattr(settings, "SPEC_SCORING_ENABLED", True, raising=False)


def _canned():
    return json.dumps({
        a: {"score": 60, "rationale": "r", "source_span": "validate the OTP within 30 seconds"}
        for a in SPEC_QUALITY_ATTRIBUTES
    })


def _doc_with_content(db, make_spec_doc):
    doc = make_spec_doc()
    rev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    rev.content_text = "The login flow MUST validate the OTP within 30 seconds."
    db.flush()
    return doc


def test_score_stamps_code_scope_by_default(db, make_spec_doc, monkeypatch):
    _enable(monkeypatch)
    monkeypatch.setattr(spec_scoring, "call_llm", lambda system, user, model=None, api_key=None, **_: _canned())
    doc = _doc_with_content(db, make_spec_doc)
    spec_scoring.score_document(db, doc)
    rows = db.query(SpecQualityScore).filter(SpecQualityScore.document_id == doc.id).all()
    assert rows and all(r.prompt_scope == "code" and r.prompt_version == 0 for r in rows)


def test_score_stamps_repository_scope_after_override(db, repo, make_spec_doc, monkeypatch):
    _enable(monkeypatch)
    captured = {}

    def fake_llm(system, user, model=None, api_key=None, **_):
        captured["system"] = system
        return _canned()

    monkeypatch.setattr(spec_scoring, "call_llm", fake_llm)
    prompt_registry.publish(db, key=KEY, scope_type="repository", repository_id=repo.id,
                            system_text="STRICT FINTECH REVIEW", user_preamble="weigh security",
                            created_by_id=repo.owner_id)
    # make_spec_doc uses the `repo` fixture, so the override applies.
    doc = _doc_with_content(db, make_spec_doc)
    spec_scoring.score_document(db, doc)
    rows = db.query(SpecQualityScore).filter(SpecQualityScore.document_id == doc.id).all()
    assert rows and all(r.prompt_scope == "repository" and r.prompt_version == 1 for r in rows)
    # the edited system_text actually reached the LLM seam
    assert captured["system"] == "STRICT FINTECH REVIEW"


# ── endpoints (owner + human only) ─────────────────────────────────────────────

def _repo_base(owner, repo):
    return f"/api/v1/repos/{owner.username}/{repo.name}/prompts/{KEY}"


def test_get_repo_prompt_effective(client, owner, repo):
    resp = client.get(_repo_base(owner, repo))
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["scope"] == "code" and body["version"] == 0 and body["override"] is None


def test_put_repo_prompt_owner_publishes(client, owner, repo):
    resp = client.put(_repo_base(owner, repo), json={"system_text": "OWNER EDIT", "note": "tune"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["version"] == 1
    got = client.get(_repo_base(owner, repo)).json()
    assert got["scope"] == "repository" and got["system_text"] == "OWNER EDIT"
    assert len(got["history"]) == 1


def test_put_repo_prompt_non_owner_forbidden(client, owner, repo, make_user):
    client.set_user(make_user(user_type="human"))
    resp = client.put(_repo_base(owner, repo), json={"system_text": "X"})
    assert resp.status_code == 403


def test_put_repo_prompt_agent_forbidden(client, owner, repo, agent_user):
    client.set_user(agent_user)
    resp = client.put(_repo_base(owner, repo), json={"system_text": "X"})
    assert resp.status_code == 403


def test_put_unknown_key_404(client, owner, repo):
    resp = client.put(f"/api/v1/repos/{owner.username}/{repo.name}/prompts/no.such.key",
                      json={"system_text": "X"})
    assert resp.status_code == 404


def test_workspace_owner_publishes(client, owner, support_ws):
    base = f"/api/v1/workspaces/{support_ws.slug}/prompts/{KEY}"
    resp = client.put(base, json={"system_text": "WS DEFAULT"})
    assert resp.status_code == 200, resp.text
    got = client.get(base).json()
    assert got["scope"] == "workspace" and got["system_text"] == "WS DEFAULT"
