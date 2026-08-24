"""Inbound signed-URL trigger for external commands (atlas).

Mint a signed URL for a command → an external system POSTs/GETs it → the command fires (enqueues an
invocation). The signature is HMAC-SHA256(trigger_secret, command_id), so the endpoint can verify the
URL is genuine and bound to THAT command; forged, tampered, wrong-command, rotated-away, or
trigger-not-configured URLs are all rejected with a uniform 401.
"""

from app.models.command import Command, CommandInvocation


def _commands(slug):
    return f"/api/v1/workspaces/{slug}/commands"


def _register(client, slug, cmd_slug="fire"):
    """A push command (endpoint is a dead local port; the best-effort push thread just fails quietly)."""
    r = client.post(_commands(slug), json={
        "slug": cmd_slug, "title": "Fire", "delivery_mode": "push",
        "endpoint_url": "http://127.0.0.1:9/run"})
    assert r.status_code == 201, r.text
    return r.json()


def _mint_url(client, slug, cmd_slug="fire"):
    r = client.post(f"{_commands(slug)}/{cmd_slug}/trigger-url")
    assert r.status_code == 201, r.text
    return r.json()


def test_mint_returns_signed_path(client, support_ws):
    _register(client, support_ws.slug)
    body = _mint_url(client, support_ws.slug)
    assert body["has_trigger"] is True
    url = body["trigger_url"]
    assert url and url.startswith("/api/v1/hooks/commands/") and "sig=" in url


def test_trigger_via_signed_url_enqueues(client, support_ws, db):
    _register(client, support_ws.slug)
    url = _mint_url(client, support_ws.slug)["trigger_url"]
    r = client.post(url, json={"hello": "world"})
    assert r.status_code == 202, r.text
    inv = db.query(CommandInvocation).filter(
        CommandInvocation.id == r.json()["invocation_id"]).first()
    assert inv is not None and inv.status == "pending" and inv.payload == {"hello": "world"}


def test_get_maps_query_params_to_payload(client, support_ws, db):
    _register(client, support_ws.slug)
    url = _mint_url(client, support_ws.slug)["trigger_url"]
    r = client.get(f"{url}&ticket=123&source=zendesk")
    assert r.status_code == 202, r.text
    inv = db.query(CommandInvocation).filter(
        CommandInvocation.id == r.json()["invocation_id"]).first()
    assert inv.payload == {"ticket": "123", "source": "zendesk"}  # sig excluded


def test_tampered_signature_rejected(client, support_ws):
    _register(client, support_ws.slug)
    url = _mint_url(client, support_ws.slug)["trigger_url"]
    tampered = url[:-1] + ("0" if url[-1] != "0" else "1")
    assert client.post(tampered).status_code == 401


def test_signature_is_bound_to_its_command(client, support_ws):
    """cmd-a's genuine signature must NOT validate against cmd-b (each has its own secret)."""
    _register(client, support_ws.slug, "cmd-a")
    b = _register(client, support_ws.slug, "cmd-b")
    _mint_url(client, support_ws.slug, "cmd-b")            # b has its own secret too
    sig_a = _mint_url(client, support_ws.slug, "cmd-a")["trigger_url"].split("sig=")[1]
    forged = f"/api/v1/hooks/commands/{b['id']}?sig={sig_a}"
    assert client.post(forged).status_code == 401


def test_rotate_invalidates_old_url(client, support_ws):
    _register(client, support_ws.slug)
    old = _mint_url(client, support_ws.slug)["trigger_url"]
    new = _mint_url(client, support_ws.slug)["trigger_url"]   # rotate
    assert old != new
    assert client.post(old).status_code == 401
    assert client.post(new).status_code == 202


def test_disable_stops_the_url(client, support_ws):
    _register(client, support_ws.slug)
    url = _mint_url(client, support_ws.slug)["trigger_url"]
    d = client.delete(f"{_commands(support_ws.slug)}/fire/trigger-url")
    assert d.status_code == 200 and d.json()["has_trigger"] is False
    assert client.post(url).status_code == 401


def test_trigger_not_configured_is_401(client, support_ws):
    cmd = _register(client, support_ws.slug)   # never minted a trigger
    r = client.post(f"/api/v1/hooks/commands/{cmd['id']}?sig=deadbeef")
    assert r.status_code == 401


def test_unknown_or_invalid_command_id_is_401(client):
    assert client.post("/api/v1/hooks/commands/not-a-uuid?sig=x").status_code == 401
    assert client.post(
        "/api/v1/hooks/commands/00000000-0000-0000-0000-000000000000?sig=x").status_code == 401


def test_disabled_command_rejects_trigger(client, support_ws, db):
    cmd = _register(client, support_ws.slug)
    url = _mint_url(client, support_ws.slug)["trigger_url"]
    row = db.query(Command).filter(Command.id == cmd["id"]).first()
    row.enabled = False
    db.commit()
    assert client.post(url).status_code == 403


def test_mint_requires_owner(client, support_ws, make_user):
    _register(client, support_ws.slug)
    client.set_user(make_user(user_type="human"))
    assert client.post(f"{_commands(support_ws.slug)}/fire/trigger-url").status_code == 403


def test_delete_command(client, support_ws, db):
    cmd = _register(client, support_ws.slug)
    assert client.delete(f"{_commands(support_ws.slug)}/{cmd['id']}").status_code == 204
    assert db.query(Command).filter(Command.id == cmd["id"]).first() is None
