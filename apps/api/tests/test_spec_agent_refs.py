"""Spec-agent chat reference injection (atlas #238).

Referencing `#N` (issues) or a spec (picker doc ref) in a chat turn resolves them repo-scoped
and injects a bounded "Referenced context" block into the model prompt; the turn returns
resolved_refs. Unresolvable refs are reported, not fatal.
"""

import pytest

from app.core.config import settings
from app.models.document import DocumentRevision
from app.services import spec_agent


@pytest.fixture(autouse=True)
def _key(monkeypatch):
    # A key makes workspace_llm resolve creds so chat() doesn't short-circuit as disabled.
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "k", raising=False)


def _capture_prompt(monkeypatch) -> dict:
    seen: dict = {}

    def fake(system, user, **kw):
        seen["user"] = user
        return "ok"

    monkeypatch.setattr(spec_agent, "call_llm", fake)
    return seen


def test_issue_reference_injected(db, repo, make_spec_doc, make_issue, monkeypatch):
    seen = _capture_prompt(monkeypatch)
    issue = make_issue()
    doc = make_spec_doc()
    out = spec_agent.chat(db, doc, [{"role": "user", "content": f"align this with #{issue.number}"}])
    assert f"[issue #{issue.number}]" in seen["user"]
    assert issue.title in seen["user"]
    assert "Referenced context" in seen["user"]
    assert any(r["kind"] == "issue" and r["number"] == issue.number and r["resolved"]
               for r in out["resolved_refs"])


def test_unknown_issue_ignored(db, make_spec_doc, monkeypatch):
    _capture_prompt(monkeypatch)
    doc = make_spec_doc()
    out = spec_agent.chat(db, doc, [{"role": "user", "content": "see #999999 please"}])
    assert out["reply"] == "ok"  # turn still succeeds
    assert any(r["ref"] == "#999999" and r["resolved"] is False for r in out["resolved_refs"])


def test_spec_reference_injected(db, repo, make_spec_doc, monkeypatch):
    seen = _capture_prompt(monkeypatch)
    target = make_spec_doc()
    rev = db.query(DocumentRevision).filter(DocumentRevision.id == target.current_revision_id).first()
    rev.content_text = "AUTH-CONTRACT-XYZ: tokens expire in 60s"
    db.flush()
    doc = make_spec_doc()
    out = spec_agent.chat(db, doc, [{"role": "user", "content": "align with the auth spec"}],
                          refs=[{"kind": "doc", "id": str(target.id)}])
    assert "AUTH-CONTRACT-XYZ" in seen["user"]
    assert any(r["kind"] == "doc" and r["resolved"] for r in out["resolved_refs"])


def test_no_refs_no_block(db, make_spec_doc, monkeypatch):
    seen = _capture_prompt(monkeypatch)
    doc = make_spec_doc()
    out = spec_agent.chat(db, doc, [{"role": "user", "content": "is the goal clear?"}])
    assert "Referenced context" not in seen["user"]
    assert out["resolved_refs"] == []


def test_endpoint_returns_resolved_refs(client, owner, repo, make_spec_doc, make_issue, monkeypatch):
    _capture_prompt(monkeypatch)
    issue = make_issue()
    doc = make_spec_doc()
    r = client.post(
        f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/agent/chat",
        json={"messages": [{"role": "user", "content": f"look at #{issue.number}"}]},
    )
    assert r.status_code == 200, r.text
    assert any(x.get("number") == issue.number and x["resolved"] for x in r.json()["resolved_refs"])
