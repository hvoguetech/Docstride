"""Spec Agent chat — reply + proposed-spec extraction (bead #112 / Phase 3)."""

import pytest

from app.core.config import settings
from app.models.document import DocumentRevision
from app.services import spec_agent


@pytest.fixture(autouse=True)
def _key(monkeypatch):
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "k", raising=False)


def _doc(db, make_spec_doc, text="## Goal\nDo X."):
    doc = make_spec_doc()
    rev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    rev.content_text = text
    db.flush()
    return doc


def test_plain_reply_no_proposal(db, make_spec_doc, monkeypatch):
    monkeypatch.setattr(spec_agent, "call_llm", lambda *a, **k: "The goal looks clear to me.")
    out = spec_agent.chat(db, _doc(db, make_spec_doc), [{"role": "user", "content": "is the goal clear?"}])
    assert out["enabled"] is True
    assert out["proposed_content"] is None
    assert "clear" in out["reply"]


def test_extracts_proposed_spec_block(db, make_spec_doc, monkeypatch):
    raw = ("Here's a tighter version.\n\n```proposed-spec\n## Goal\nDo X, measurably, within 60s.\n```")
    monkeypatch.setattr(spec_agent, "call_llm", lambda *a, **k: raw)
    out = spec_agent.chat(db, _doc(db, make_spec_doc), [{"role": "user", "content": "make the goal measurable"}])
    assert out["proposed_content"] == "## Goal\nDo X, measurably, within 60s."
    assert "```" not in out["reply"]  # block stripped from the prose reply


def test_disabled_without_key(db, make_spec_doc, monkeypatch):
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", None, raising=False)
    out = spec_agent.chat(db, _doc(db, make_spec_doc), [{"role": "user", "content": "hi"}])
    assert out["enabled"] is False and out["proposed_content"] is None


def test_endpoint(client, owner, repo, make_spec_doc, db, monkeypatch):
    monkeypatch.setattr(spec_agent, "call_llm", lambda *a, **k: "ok\n```proposed-spec\nNEW\n```")
    doc = _doc(db, make_spec_doc)
    r = client.post(f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/agent/chat",
                    json={"messages": [{"role": "user", "content": "improve it"}]})
    assert r.status_code == 200, r.text
    assert r.json()["proposed_content"] == "NEW"


# ── nested-fence extraction (_split_proposal): a spec with ```mermaid / ```code fences must NOT be
#    truncated at the first inner fence. The FOUR-backtick wrapper keeps balanced inner fences in the
#    body; the extractor closes on the LAST fence line whose run is >= the opener's. ──────────────────

def test_split_proposal_preserves_nested_mermaid():
    body = ("# Payments Spec\n\n## Flow\n```mermaid\ngraph TD\n  A[Cart] --> B[Checkout]\n```\n\n"
            "## Acceptance Criteria\n- Works")
    reply, proposed = spec_agent._split_proposal("Here's the revised spec.\n\n````proposed-spec\n" + body + "\n````")
    assert proposed == body                         # nothing after the diagram is dropped
    assert "```mermaid" in proposed                 # the diagram fence survives
    assert "## Acceptance Criteria" in proposed
    assert reply == "Here's the revised spec." and "proposed-spec" not in reply


def test_split_proposal_preserves_nested_code_and_trailing_section():
    body = '## Config\n```json\n{"a": 1}\n```\n\n## Notes\nDone.'
    _reply, proposed = spec_agent._split_proposal("````proposed-spec\n" + body + "\n````")
    assert proposed == body and "## Notes" in proposed


def test_split_proposal_legacy_three_backtick_wrapper():
    # Back-compat: a bare 3-backtick wrapper with no inner fences still round-trips.
    reply, proposed = spec_agent._split_proposal("ok\n```proposed-spec\n## Goal\nDo X.\n```")
    assert proposed == "## Goal\nDo X." and reply == "ok"


def test_split_proposal_unclosed_wrapper_captures_to_end():
    # A wrapper the model never closed (e.g. token limit) captures its head rather than nothing.
    reply, proposed = spec_agent._split_proposal("here\n````proposed-spec\n## Goal\nDo X.")
    assert proposed == "## Goal\nDo X." and reply == "here"


def test_chat_preserves_mermaid_in_proposal(db, make_spec_doc, monkeypatch):
    body = "# Spec\n\n## Flow\n```mermaid\ngraph TD\n  A --> B\n```\n\n## AC\n- ok"
    raw = "Revised.\n\n````proposed-spec\n" + body + "\n````"
    monkeypatch.setattr(spec_agent, "call_llm", lambda *a, **k: raw)
    out = spec_agent.chat(db, _doc(db, make_spec_doc), [{"role": "user", "content": "add a flow diagram"}])
    assert out["proposed_content"] == body
    assert "```mermaid" in out["proposed_content"] and "## AC" in out["proposed_content"]
