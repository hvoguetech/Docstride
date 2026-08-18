"""Assistant-generated files (ChatGPT-style, no slash command): when the model calls the
``create_file`` tool, the turn persists a workspace file and carries it on the message ``meta`` so
the transcript can render a download card. Model tool-calls are mocked at the llm_router seam."""

import json

from app.models.file import FileAsset


class _Fn:
    def __init__(self, name, arguments):
        self.name = name
        self.arguments = arguments


class _TC:
    def __init__(self, fn):
        self.function = fn


class _Msg:
    def __init__(self, content, tool_calls=None):
        self.content = content
        self.tool_calls = tool_calls


def test_assistant_generates_a_downloadable_file(client, owner, support_ws, db, monkeypatch):
    from app.services import llm_router
    monkeypatch.setattr(
        llm_router, "complete_with_tools",
        lambda *a, **k: _Msg("Here's your file.", [
            _TC(_Fn("create_file", json.dumps(
                {"filename": "release-notes", "content": "# Release Notes\n\n- shipped Ask CTA"})))]),
    )

    slug = support_ws.slug
    sid = client.post(f"/api/v1/workspaces/{slug}/chat-sessions", json={}).json()["id"]
    client.post(f"/api/v1/chat-sessions/{sid}/messages",
                json={"content": "make a markdown file of the release notes"})

    r = client.post(f"/api/v1/chat-sessions/{sid}/assistant", json={})
    assert r.status_code == 201, r.text
    f = (r.json().get("meta") or {}).get("file")
    # extension normalized, mime + size populated
    assert f and f["name"] == "release-notes.md" and f["mime_type"] == "text/markdown"
    assert f["size_bytes"] > 0

    # persisted as a workspace FileAsset…
    asset = db.query(FileAsset).filter(FileAsset.id == f["id"]).first()
    assert asset is not None and asset.workspace_id == support_ws.id

    # …and it downloads with the generated content via the existing files endpoint
    dl = client.get(f"/api/v1/workspaces/{slug}/files/{f['id']}/download")
    assert dl.status_code == 200
    assert b"Release Notes" in dl.content


def test_plain_reply_carries_no_file(client, owner, support_ws, db, monkeypatch):
    from app.services import llm_router
    monkeypatch.setattr(llm_router, "complete_with_tools",
                        lambda *a, **k: _Msg("Just a normal answer.", None))

    slug = support_ws.slug
    sid = client.post(f"/api/v1/workspaces/{slug}/chat-sessions", json={}).json()["id"]
    client.post(f"/api/v1/chat-sessions/{sid}/messages", json={"content": "hello"})
    r = client.post(f"/api/v1/chat-sessions/{sid}/assistant", json={})
    assert r.status_code == 201
    assert r.json()["content"] == "Just a normal answer."
    assert not (r.json().get("meta") or {}).get("file")


def test_falls_back_to_plain_completion_when_tools_unavailable(client, owner, support_ws, db, monkeypatch):
    """A model/proxy without tool support returns None from complete_with_tools — the turn must still
    reply via the plain completion path (no regression to ordinary chat)."""
    from app.services import llm_router
    monkeypatch.setattr(llm_router, "complete_with_tools", lambda *a, **k: None)
    monkeypatch.setattr(llm_router, "complete", lambda *a, **k: "fallback reply")

    slug = support_ws.slug
    sid = client.post(f"/api/v1/workspaces/{slug}/chat-sessions", json={}).json()["id"]
    client.post(f"/api/v1/chat-sessions/{sid}/messages", json={"content": "hi"})
    r = client.post(f"/api/v1/chat-sessions/{sid}/assistant", json={})
    assert r.status_code == 201
    assert r.json()["content"] == "fallback reply"
    assert not (r.json().get("meta") or {}).get("file")
