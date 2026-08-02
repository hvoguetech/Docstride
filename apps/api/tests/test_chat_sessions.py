"""First-class chat sessions (atlas #527): create, list, message, and the unification
invariant that a spec's own /session/ thread is backed by a ChatSession with session_id set."""

from app.models.chat_session import ChatSession
from app.models.session_message import SessionMessage


def test_create_list_and_message(client, owner, support_ws, db):
    slug = support_ws.slug
    r = client.post(f"/api/v1/workspaces/{slug}/chat-sessions", json={})
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    assert r.json()["workspace_id"] == str(support_ws.id)
    assert r.json()["document_id"] is None  # a general, spec-less chat

    m = client.post(f"/api/v1/chat-sessions/{sid}/messages",
                    json={"role": "user", "content": "Kick off a spec about billing"})
    assert m.status_code == 201, m.text
    assert m.json()["session_id"] == sid

    # First user turn names an untitled session, and the list surfaces it with a preview + count.
    assert client.get(f"/api/v1/chat-sessions/{sid}").json()["title"] == "Kick off a spec about billing"
    lst = client.get(f"/api/v1/workspaces/{slug}/chat-sessions").json()["sessions"]
    row = next(s for s in lst if s["id"] == sid)
    assert row["message_count"] == 1 and row["last_message"].startswith("Kick off")

    msgs = client.get(f"/api/v1/chat-sessions/{sid}/messages").json()["messages"]
    assert [x["content"] for x in msgs] == ["Kick off a spec about billing"]


def test_empty_message_rejected(client, owner, support_ws, db):
    sid = client.post(f"/api/v1/workspaces/{support_ws.slug}/chat-sessions", json={}).json()["id"]
    assert client.post(f"/api/v1/chat-sessions/{sid}/messages", json={"content": "   "}).status_code == 422


def test_doc_session_message_is_unified_under_a_chat_session(client, owner, repo, make_spec_doc, db):
    """Posting to a doc's legacy /session/ thread now also binds session_id to a ChatSession
    created for that document — so every message is part of a session (the unification)."""
    doc = make_spec_doc()
    r = client.post(
        f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/session/messages",
        json={"role": "user", "content": "spec chat"},
    )
    assert r.status_code == 201, r.text

    cs = db.query(ChatSession).filter(ChatSession.document_id == doc.id).first()
    assert cs is not None
    msg = db.query(SessionMessage).filter(SessionMessage.document_id == doc.id).first()
    assert msg.session_id is not None and str(msg.session_id) == str(cs.id)


def test_stranger_cannot_access_session(client, owner, support_ws, make_user, db):
    sid = client.post(f"/api/v1/workspaces/{support_ws.slug}/chat-sessions", json={}).json()["id"]
    client.set_user(make_user())  # not the creator, not a member
    assert client.get(f"/api/v1/chat-sessions/{sid}/messages").status_code in (403, 404)
