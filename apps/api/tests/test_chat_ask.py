"""The "Ask" CTA on a chat conversation (chat_ask): pick people/teams → each gets an inbox
notification that deep-links back to the chat, and the note is posted as a turn. Reuses the shared
mention pipeline (services.mentions), so the inbox surface is the existing one (atlas #154)."""

from app.models.mention import Mention
from app.models.team import Team, TeamMember


def test_ask_notifies_recipient_via_inbox(client, owner, support_ws, make_user, db):
    slug = support_ws.slug
    sid = client.post(f"/api/v1/workspaces/{slug}/chat-sessions",
                      json={"title": "Billing idea"}).json()["id"]
    recipient = make_user()

    r = client.post(f"/api/v1/chat-sessions/{sid}/ask",
                    json={"text": "can you review this before I spec it?",
                          "usernames": [recipient.username]})
    assert r.status_code == 201, r.text
    assert r.json()["notified"] == 1

    # The ask is posted as a real turn in the conversation.
    msgs = client.get(f"/api/v1/chat-sessions/{sid}/messages").json()["messages"]
    assert any(m["content"] == "can you review this before I spec it?" for m in msgs)

    # A chat_ask mention row exists, authored by the asker.
    m = (db.query(Mention)
         .filter(Mention.source_type == "chat_ask", Mention.mentioned_user_id == recipient.id)
         .first())
    assert m is not None and str(m.author_id) == str(owner.id)

    # The recipient sees it in their own inbox, deep-linked back to the chat.
    client.set_user(recipient)
    inbox = client.get("/api/v1/me/mentions").json()
    assert inbox["unread_count"] >= 1
    item = next(i for i in inbox["items"] if i["source_type"] == "chat_ask")
    assert item["link"].startswith(f"/builder?chat={sid}&msg=")   # anchored to the ask message
    assert "Billing idea" in item["title"]
    assert item["author_username"] == owner.username


def test_ask_expands_a_team_to_its_members(client, owner, support_ws, make_user, db):
    slug = support_ws.slug
    sid = client.post(f"/api/v1/workspaces/{slug}/chat-sessions", json={}).json()["id"]

    a, b = make_user(), make_user()
    team = Team(workspace_id=support_ws.id, name="Reviewers", created_by=owner.id)
    db.add(team)
    db.flush()
    db.add_all([TeamMember(team_id=team.id, user_id=a.id),
                TeamMember(team_id=team.id, user_id=b.id)])
    db.flush()

    r = client.post(f"/api/v1/chat-sessions/{sid}/ask",
                    json={"text": "team, thoughts?", "team_ids": [str(team.id)]})
    assert r.status_code == 201, r.text
    assert r.json()["notified"] == 2
    got = {m.mentioned_user_id for m in
           db.query(Mention).filter(Mention.source_type == "chat_ask").all()}
    assert {a.id, b.id} <= got


def test_ask_resolves_at_handles_in_the_note(client, owner, support_ws, make_user, db):
    """@handles typed into the note are resolved too — not just the explicit picker list."""
    sid = client.post(f"/api/v1/workspaces/{support_ws.slug}/chat-sessions", json={}).json()["id"]
    r = make_user()
    resp = client.post(f"/api/v1/chat-sessions/{sid}/ask",
                       json={"text": f"hey @{r.username} thoughts?"})
    assert resp.status_code == 201, resp.text
    assert resp.json()["notified"] == 1


def test_ask_requires_a_note_and_at_least_one_recipient(client, owner, support_ws, make_user, db):
    sid = client.post(f"/api/v1/workspaces/{support_ws.slug}/chat-sessions", json={}).json()["id"]
    # Empty note → 422 even with a recipient.
    assert client.post(f"/api/v1/chat-sessions/{sid}/ask",
                       json={"text": "  ", "usernames": [make_user().username]}).status_code == 422
    # No recipients → 422.
    assert client.post(f"/api/v1/chat-sessions/{sid}/ask",
                       json={"text": "anyone?"}).status_code == 422


def test_ask_excludes_the_author_even_if_self_mentioned(client, owner, support_ws, make_user, db):
    sid = client.post(f"/api/v1/workspaces/{support_ws.slug}/chat-sessions", json={}).json()["id"]
    # Asking only yourself notifies nobody → 422 (nothing to send).
    resp = client.post(f"/api/v1/chat-sessions/{sid}/ask",
                       json={"text": "note to self", "usernames": [owner.username]})
    assert resp.status_code == 422
