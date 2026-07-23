"""In-app Assistant — context-aware read-only Q&A (atlas #253).

The LLM boundary (call_llm) and the key resolver are patched so tests are deterministic and
offline. They assert the real logic: grounded-context assembly (issue/run/note/tab), the human
label, the disabled-without-key path, and endpoint wiring/auth.
"""

import app.services.assistant as assistant_mod
from app.services import assistant


class _Creds:
    api_key = "test-key"
    model = "claude-test"


def _force_key(monkeypatch):
    monkeypatch.setattr(assistant_mod.ai_stage_resolver, "effective_creds_for_repository",
                        lambda db, repository, stage: _Creds())


def _capture_llm(monkeypatch):
    """Patch call_llm to record the prompt and return a canned reply."""
    seen = {}
    def fake(system, user, **kw):
        seen["system"], seen["user"] = system, user
        return "canned reply"
    monkeypatch.setattr(assistant_mod, "call_llm", fake)
    return seen


def test_issue_context_grounds_prompt(db, repo, owner, make_issue, monkeypatch):
    _force_key(monkeypatch)
    seen = _capture_llm(monkeypatch)
    issue = make_issue()
    out = assistant.chat(
        db, repo, owner.username, repo.name,
        {"kind": "issue", "ref": f"#{issue.number}"},
        [{"role": "user", "content": "what is this about?"}],
    )
    assert out["enabled"] is True
    assert out["reply"] == "canned reply"
    assert out["context_label"] == f"Issues · #{issue.number}"
    # the issue was actually resolved and injected into the prompt (grounding)
    assert f"issue #{issue.number}" in seen["user"]
    assert issue.title in seen["user"]


def test_unknown_issue_degrades_but_keeps_label(db, repo, owner, monkeypatch):
    _force_key(monkeypatch)
    _capture_llm(monkeypatch)
    out = assistant.chat(
        db, repo, owner.username, repo.name,
        {"kind": "issue", "ref": "#99999"},
        [{"role": "user", "content": "hi"}],
    )
    assert out["context_label"] == "Issues · #99999"
    assert out["enabled"] is True


def test_note_context(db, repo, owner, monkeypatch):
    _force_key(monkeypatch)
    seen = _capture_llm(monkeypatch)
    from app.models.note import Note
    note = Note(repository_id=repo.id, title="Deploy steps", body="1. build 2. ship", tags=["ops"])
    db.add(note)
    db.flush()
    out = assistant.chat(
        db, repo, owner.username, repo.name,
        {"kind": "note", "id": str(note.id)}, [{"role": "user", "content": "summarize"}],
    )
    assert out["context_label"] == "Notes"
    assert "Deploy steps" in seen["user"]


def test_tab_level_label(db, repo, owner, monkeypatch):
    _force_key(monkeypatch)
    _capture_llm(monkeypatch)
    out = assistant.chat(
        db, repo, owner.username, repo.name,
        {"kind": "board"}, [{"role": "user", "content": "hi"}],
    )
    assert out["context_label"] == "Board"


def test_disabled_without_key(db, repo, owner, monkeypatch):
    monkeypatch.setattr(assistant_mod.ai_stage_resolver, "effective_creds_for_repository",
                        lambda db, repository, stage: type("C", (), {"api_key": None, "model": None})())
    out = assistant.chat(
        db, repo, owner.username, repo.name,
        {"kind": "issues"}, [{"role": "user", "content": "hi"}],
    )
    assert out["enabled"] is False
    assert "isn't configured" in out["reply"]


def test_doc_reference_injected(db, repo, owner, make_spec_doc, monkeypatch):
    _force_key(monkeypatch)
    seen = _capture_llm(monkeypatch)
    doc = make_spec_doc()
    out = assistant.chat(
        db, repo, owner.username, repo.name, {"kind": "issues"},
        [{"role": "user", "content": "summarize the referenced spec"}],
        refs=[{"kind": "doc", "id": str(doc.id)}],
    )
    assert any(r.get("kind") == "doc" and r.get("resolved") for r in out["resolved_refs"])
    assert "[spec:" in seen["user"]  # the referenced spec was injected into the prompt


def test_issue_reference_from_text(db, repo, owner, make_issue, monkeypatch):
    _force_key(monkeypatch)
    seen = _capture_llm(monkeypatch)
    issue = make_issue()
    out = assistant.chat(
        db, repo, owner.username, repo.name, {"kind": "issues"},
        [{"role": "user", "content": f"how does this compare to #{issue.number}?"}],
    )
    assert any(r.get("kind") == "issue" and r.get("number") == issue.number
               for r in out["resolved_refs"])
    assert f"issue #{issue.number}" in seen["user"]


def test_endpoint_accepts_refs(client, owner, repo, make_spec_doc, monkeypatch):
    _force_key(monkeypatch)
    _capture_llm(monkeypatch)
    doc = make_spec_doc()
    r = client.post(
        f"/api/v1/repos/{owner.username}/{repo.name}/assistant/chat",
        json={"messages": [{"role": "user", "content": "x"}],
              "context": {"kind": "issues"},
              "refs": [{"kind": "doc", "id": str(doc.id)}]},
    )
    assert r.status_code == 200, r.text
    assert any(rr["kind"] == "doc" for rr in r.json()["resolved_refs"])


def test_chat_endpoint(client, owner, repo, monkeypatch):
    _force_key(monkeypatch)
    _capture_llm(monkeypatch)
    r = client.post(
        f"/api/v1/repos/{owner.username}/{repo.name}/assistant/chat",
        json={"messages": [{"role": "user", "content": "hi"}], "context": {"kind": "issues"}},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["reply"] == "canned reply"
    assert body["context_label"] == "Issues"
