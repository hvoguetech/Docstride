"""External-pipeline event triggers + push delivery (docs/external-pipelines-plan.md).

Triggers bind an event_bus event to a command so it auto-invokes; we drive ``on_event`` directly
(passing the test db) rather than through a live emit. Push is validated at the signature + create
level (no real webhook is sent in tests).
"""

from app.models.command import Command, CommandInvocation
from app.services import command_dispatch


def _mint(client, slug, key="spec_writer"):
    return client.post(f"/api/v1/workspaces/{slug}/agents/{key}/mint-key", json={}).json()["username"]


def _cmds(slug):
    return f"/api/v1/workspaces/{slug}/commands"


def test_trigger_crud_and_fires(client, support_ws, db):
    agent = _mint(client, support_ws.slug)
    assert client.post(_cmds(support_ws.slug), json={
        "slug": "onissue", "title": "On issue", "agent_username": agent}).status_code == 201

    tr = client.post(f"{_cmds(support_ws.slug)}/onissue/triggers", json={"event_key": "issue_created"})
    assert tr.status_code == 201, tr.text
    assert any(t["event_key"] == "issue_created"
               for t in client.get(f"{_cmds(support_ws.slug)}/onissue/triggers").json())

    # fire the event → an invocation is enqueued for the command's agent
    assert command_dispatch.on_event("issue_created", {"workspace_id": str(support_ws.id)}, db=db) == 1
    cmd = db.query(Command).filter(Command.workspace_id == support_ws.id, Command.slug == "onissue").first()
    inv = db.query(CommandInvocation).filter(CommandInvocation.command_id == cmd.id).first()
    assert inv is not None and inv.status == "pending"

    # delete the trigger → no more invocations
    assert client.delete(f"{_cmds(support_ws.slug)}/triggers/{tr.json()['id']}").status_code == 204
    assert command_dispatch.on_event("issue_created", {"workspace_id": str(support_ws.id)}, db=db) == 0


def test_trigger_filter_matches(client, support_ws, db):
    agent = _mint(client, support_ws.slug)
    client.post(_cmds(support_ws.slug), json={"slug": "bugs", "title": "Bugs", "agent_username": agent})
    client.post(f"{_cmds(support_ws.slug)}/bugs/triggers",
                json={"event_key": "issue_labeled", "filter": {"type": "bug"}})
    assert command_dispatch.on_event(
        "issue_labeled", {"workspace_id": str(support_ws.id), "type": "feature"}, db=db) == 0
    assert command_dispatch.on_event(
        "issue_labeled", {"workspace_id": str(support_ws.id), "type": "bug"}, db=db) == 1


def test_trigger_unknown_event_422(client, support_ws):
    agent = _mint(client, support_ws.slug)
    client.post(_cmds(support_ws.slug), json={"slug": "x", "title": "X", "agent_username": agent})
    assert client.post(f"{_cmds(support_ws.slug)}/x/triggers",
                       json={"event_key": "not_an_event"}).status_code == 422


def test_event_without_workspace_is_noop(db):
    # An event we can't attribute to a workspace enqueues nothing.
    assert command_dispatch.on_event("issue_created", {"foo": "bar"}, db=db) == 0


def test_push_signature_deterministic():
    body = b'{"a":1}'
    sig = command_dispatch.sign("shh", body)
    assert sig and sig.startswith("sha256=")
    assert command_dispatch.sign("shh", body) == sig     # deterministic
    assert command_dispatch.sign(None, body) is None      # no secret → no signature


def test_push_command_requires_endpoint(client, support_ws):
    agent = _mint(client, support_ws.slug)
    r = client.post(_cmds(support_ws.slug), json={
        "slug": "p", "title": "P", "agent_username": agent, "delivery_mode": "push"})
    assert r.status_code == 422


def test_push_command_stores_encrypted_secret(client, support_ws, db):
    agent = _mint(client, support_ws.slug)
    r = client.post(_cmds(support_ws.slug), json={
        "slug": "pushy", "title": "Pushy", "agent_username": agent, "delivery_mode": "push",
        "endpoint_url": "https://example.test/hook", "signing_secret": "s3cr3t"})
    assert r.status_code == 201 and r.json()["delivery_mode"] == "push"
    cmd = db.query(Command).filter(Command.workspace_id == support_ws.id, Command.slug == "pushy").first()
    assert cmd.endpoint_url == "https://example.test/hook"
    assert cmd.signing_secret_enc and cmd.signing_secret_enc != "s3cr3t"   # stored encrypted
