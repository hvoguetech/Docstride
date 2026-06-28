"""Workspace Slack install (OAuth) + channel mapping + event routing."""

import pytest

from app.core.config import settings
from app.core.crypto import encrypt_secret
from app.models.support import SupportCustomer, SupportConnector, WorkspaceSlackInstall
from app.services import slack_install
from app.services.connectors import slack_api


def _install(db, ws, *, team_id="T1"):
    inst = WorkspaceSlackInstall(workspace_id=ws.id, team_id=team_id, team_name="Acme HQ",
                                 bot_user_id="U0", bot_token_enc=encrypt_secret("xoxb-test"))
    db.add(inst)
    db.flush()
    return inst


# --- state signing ---

def test_state_roundtrip():
    tok = slack_install.sign_state("ws-123")
    assert slack_install.verify_state(tok) == "ws-123"


def test_state_tamper_rejected():
    import base64
    # A forged token with a wrong signature must be rejected.
    forged = base64.urlsafe_b64encode(b"ws-123:9999999999:deadbeef").decode()
    assert slack_install.verify_state(forged) is None
    assert slack_install.verify_state("garbage") is None


# --- routing ---

def test_resolve_customer_by_team_channel(db, support_ws):
    _install(db, support_ws, team_id="TROUTE")
    cust = SupportCustomer(name="Acme", workspace_id=support_ws.id)
    db.add(cust)
    db.flush()
    db.add(SupportConnector(customer_id=cust.id, channel="slack", routing_ref="CHAN1",
                            enabled=True, webhook_token="wt-route"))
    db.flush()
    got = slack_install.resolve_customer_by_team_channel(db, "TROUTE", "CHAN1")
    assert got is not None and got.id == cust.id
    # unmapped channel / unknown team → None
    assert slack_install.resolve_customer_by_team_channel(db, "TROUTE", "NOPE") is None
    assert slack_install.resolve_customer_by_team_channel(db, "OTHER", "CHAN1") is None


# --- endpoints ---

def test_status_not_configured(client, db, support_ws, monkeypatch):
    monkeypatch.setattr(settings, "SLACK_CLIENT_ID", None)
    resp = client.get(f"/api/v1/workspaces/{support_ws.slug}/slack-app")
    assert resp.status_code == 200
    body = resp.json()
    assert body["configured"] is False and body["connected"] is False and body["authorize_url"] is None


def test_status_configured_gives_authorize_url(client, db, support_ws, monkeypatch):
    monkeypatch.setattr(settings, "SLACK_CLIENT_ID", "cid")
    monkeypatch.setattr(settings, "SLACK_CLIENT_SECRET", "csec")
    resp = client.get(f"/api/v1/workspaces/{support_ws.slug}/slack-app")
    body = resp.json()
    assert body["configured"] is True and body["connected"] is False
    assert body["authorize_url"].startswith("https://slack.com/oauth/v2/authorize?")


def test_status_connected(client, db, support_ws):
    _install(db, support_ws, team_id="TCONN")
    resp = client.get(f"/api/v1/workspaces/{support_ws.slug}/slack-app")
    body = resp.json()
    assert body["connected"] is True and body["team_name"] == "Acme HQ"


def test_channels_requires_install(client, db, support_ws):
    resp = client.get(f"/api/v1/workspaces/{support_ws.slug}/slack-app/channels")
    assert resp.status_code == 400


def test_channels_lists(client, db, support_ws, monkeypatch):
    _install(db, support_ws, team_id="TCHAN")
    monkeypatch.setattr(slack_api, "list_channels",
                        lambda token, **k: [{"id": "C1", "name": "general", "is_private": False, "is_member": True}])
    resp = client.get(f"/api/v1/workspaces/{support_ws.slug}/slack-app/channels")
    assert resp.status_code == 200
    assert resp.json()[0]["id"] == "C1"


def test_oauth_callback_creates_install(client, db, support_ws, monkeypatch):
    monkeypatch.setattr(slack_api, "exchange_code", lambda code, ru: {
        "ok": True, "access_token": "xoxb-real", "bot_user_id": "UBOT",
        "scope": "channels:read", "team": {"id": "TNEW", "name": "New Team"},
        "authed_user": {"id": "UADMIN"},
    })
    state = slack_install.sign_state(str(support_ws.id))
    resp = client.get(f"/api/v1/slack/oauth/callback?code=abc&state={state}", follow_redirects=False)
    assert resp.status_code in (302, 307)
    assert "slack_connected" in resp.headers["location"]
    inst = db.query(WorkspaceSlackInstall).filter(
        WorkspaceSlackInstall.workspace_id == support_ws.id).first()
    assert inst is not None and inst.team_id == "TNEW"


def test_oauth_callback_bad_state(client, db, support_ws):
    resp = client.get("/api/v1/slack/oauth/callback?code=abc&state=bad", follow_redirects=False)
    assert resp.status_code in (302, 307)
    assert "slack_error=bad_state" in resp.headers["location"]


def test_set_slack_channel_enforces_one_per_client(client, db, support_ws):
    _install(db, support_ws, team_id="TMAP")
    a = SupportCustomer(name="A", workspace_id=support_ws.id)
    b = SupportCustomer(name="B", workspace_id=support_ws.id)
    db.add_all([a, b])
    db.flush()
    base = f"/api/v1/workspaces/{support_ws.slug}/support/customers"
    r1 = client.put(f"{base}/{a.id}/slack-channel", json={"channel_id": "C9", "channel_name": "acme"})
    assert r1.status_code == 200
    # same channel to another client → 409
    r2 = client.put(f"{base}/{b.id}/slack-channel", json={"channel_id": "C9"})
    assert r2.status_code == 409
    # a different channel is fine
    r3 = client.put(f"{base}/{b.id}/slack-channel", json={"channel_id": "C10"})
    assert r3.status_code == 200
    assert slack_install.resolve_customer_by_team_channel(db, "TMAP", "C9").id == a.id


def test_set_slack_channel_requires_install(client, db, support_ws):
    c = SupportCustomer(name="NoSlack", workspace_id=support_ws.id)
    db.add(c)
    db.flush()
    resp = client.put(
        f"/api/v1/workspaces/{support_ws.slug}/support/customers/{c.id}/slack-channel",
        json={"channel_id": "C1"})
    assert resp.status_code == 400
