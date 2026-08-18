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


def test_promote_creates_blank_spec_and_attaches_transcript(client, owner, support_ws, db):
    slug = support_ws.slug
    sid = client.post(f"/api/v1/workspaces/{slug}/chat-sessions", json={"title": "Billing idea"}).json()["id"]
    client.post(f"/api/v1/chat-sessions/{sid}/messages", json={"content": "we need invoicing"})

    r = client.post(f"/api/v1/chat-sessions/{sid}/promote", json={})
    assert r.status_code == 200, r.text
    doc_id = r.json()["document_id"]

    assert client.get(f"/api/v1/chat-sessions/{sid}").json()["document_id"] == doc_id
    # the conversation is re-pointed onto the new spec
    msgs = db.query(SessionMessage).filter(SessionMessage.session_id == sid).all()
    assert msgs and all(str(m.document_id) == doc_id for m in msgs)
    # idempotent: promoting again returns the same doc, doesn't make a second
    again = client.post(f"/api/v1/chat-sessions/{sid}/promote", json={}).json()
    assert again["document_id"] == doc_id and again.get("already_promoted") is True


def test_promote_unknown_type_is_422(client, owner, support_ws, db):
    sid = client.post(f"/api/v1/workspaces/{support_ws.slug}/chat-sessions", json={}).json()["id"]
    r = client.post(f"/api/v1/chat-sessions/{sid}/promote", json={"category_slug": "nope-not-a-real-type"})
    assert r.status_code == 422


def test_promote_draft_seeds_spec_writer_run(client, owner, support_ws, db, monkeypatch):
    """The /spec command (draft=True) creates the spec AND launches a spec_writer run seeded by the
    transcript + the extra prompt — instead of a blank doc."""
    from app.services import agent_dispatcher
    from app.models.agent_trace import AgentRun

    dispatched = []
    monkeypatch.setattr(agent_dispatcher, "get_dispatcher",
                        lambda: type("_D", (), {"dispatch": lambda self, rid: dispatched.append(rid)})())

    slug = support_ws.slug
    sid = client.post(f"/api/v1/workspaces/{slug}/chat-sessions", json={"title": "Billing idea"}).json()["id"]
    client.post(f"/api/v1/chat-sessions/{sid}/messages", json={"content": "we need invoicing with tax"})

    r = client.post(f"/api/v1/chat-sessions/{sid}/promote",
                    json={"draft": True, "instruction": "focus on multi-currency"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["drafting"] is True and body.get("run_id") and body.get("stream_url")
    doc_id = body["document_id"]

    run = db.query(AgentRun).filter(AgentRun.id == body["run_id"]).first()
    assert run is not None and run.runtime == "spec_writer"
    assert str(run.engine_input["document_id"]) == doc_id
    prompt = run.engine_input["prompt"]
    assert "focus on multi-currency" in prompt          # the extra prompt shapes the draft
    assert "we need invoicing with tax" in prompt        # the transcript is the source material
    assert dispatched == [body["run_id"]]                # the run was dispatched

    # the conversation is still re-pointed onto the new spec
    msgs = db.query(SessionMessage).filter(SessionMessage.session_id == sid).all()
    assert msgs and all(str(m.document_id) == doc_id for m in msgs)


def test_promote_files_repoless_spec_into_drafts_folder(client, owner, support_ws, db):
    """A repo-less (workspace-level) spec is filed into the workspace's 'Drafts' folder on creation,
    and the folder is get-or-created (reused, not duplicated)."""
    from app.models.document import Document, Folder

    slug = support_ws.slug
    sid = client.post(f"/api/v1/workspaces/{slug}/chat-sessions", json={"title": "Idea"}).json()["id"]
    client.post(f"/api/v1/chat-sessions/{sid}/messages", json={"content": "an idea"})
    r = client.post(f"/api/v1/chat-sessions/{sid}/promote", json={})
    assert r.status_code == 200, r.text

    doc = db.query(Document).filter(Document.id == r.json()["document_id"]).first()
    assert doc.folder_id is not None
    folder = db.query(Folder).filter(Folder.id == doc.folder_id).first()
    assert folder is not None and folder.name == "Drafts"
    assert folder.workspace_id == support_ws.id and folder.repository_id is None

    # A second promote reuses the SAME Drafts folder — no duplicate.
    sid2 = client.post(f"/api/v1/workspaces/{slug}/chat-sessions", json={}).json()["id"]
    r2 = client.post(f"/api/v1/chat-sessions/{sid2}/promote", json={})
    doc2 = db.query(Document).filter(Document.id == r2.json()["document_id"]).first()
    assert doc2.folder_id == doc.folder_id
    assert db.query(Folder).filter(Folder.workspace_id == support_ws.id,
                                   Folder.name == "Drafts").count() == 1


def test_session_folder_assign_list_and_remove(client, owner, support_ws, db):
    """A chat can be filed into a folder (trimmed), the list returns it, a partial update (title only)
    doesn't clobber the folder, and folder=null removes it."""
    slug = support_ws.slug
    sid = client.post(f"/api/v1/workspaces/{slug}/chat-sessions", json={}).json()["id"]

    r = client.patch(f"/api/v1/chat-sessions/{sid}", json={"folder": "  test  "})
    assert r.status_code == 200 and r.json()["folder"] == "test"
    lst = client.get(f"/api/v1/workspaces/{slug}/chat-sessions").json()["sessions"]
    assert next(s for s in lst if s["id"] == sid)["folder"] == "test"

    # Renaming (title only) must NOT wipe the folder — only provided fields change.
    client.patch(f"/api/v1/chat-sessions/{sid}", json={"title": "Renamed"})
    got = client.get(f"/api/v1/chat-sessions/{sid}").json()
    assert got["title"] == "Renamed" and got["folder"] == "test"

    assert client.patch(f"/api/v1/chat-sessions/{sid}", json={"folder": None}).json()["folder"] is None


def test_assistant_reply_persists_and_reads_back(client, owner, support_ws, db, monkeypatch):
    from app.services import llm_router
    # The assistant turn now routes through tool-calling (the create_file tool). Stub that seam;
    # tool_calls=None → a plain text reply, exactly as before.
    monkeypatch.setattr(llm_router, "complete_with_tools",
                        lambda *a, **k: type("_M", (), {"content": "Here is a plan.", "tool_calls": None})())
    sid = client.post(f"/api/v1/workspaces/{support_ws.slug}/chat-sessions", json={}).json()["id"]
    client.post(f"/api/v1/chat-sessions/{sid}/messages", json={"content": "help me scope this"})

    r = client.post(f"/api/v1/chat-sessions/{sid}/assistant", json={})
    assert r.status_code == 201, r.text
    assert r.json()["role"] == "assistant" and r.json()["content"] == "Here is a plan."
    roles = [m["role"] for m in client.get(f"/api/v1/chat-sessions/{sid}/messages").json()["messages"]]
    assert roles == ["user", "assistant"]
