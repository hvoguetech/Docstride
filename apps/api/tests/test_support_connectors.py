"""Per-customer connector config + token-routed webhooks + secret encryption."""

import hashlib
import hmac
import json
import time

import pytest

from app.models.support import SupportConnector, SupportTicket
from app.services import connector_config


def _sign(secret, raw, ts=None):
    ts = ts or str(int(time.time()))
    base = b"v0:" + ts.encode() + b":" + raw
    return ts, "v0=" + hmac.new(secret.encode(), base, hashlib.sha256).hexdigest()


def _slack_message(text, msg_id="m-1"):
    return {"type": "event_callback", "team_id": "T1", "event_id": "E1",
            "event": {"type": "message", "user": "U1", "text": text,
                      "channel": "C1", "ts": "1700.1", "client_msg_id": msg_id}}


@pytest.fixture()
def customer(client, db):
    resp = client.post("/api/v1/support/customers", json={"name": "Acme Corp"})
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def test_create_and_upsert_connector_masks_secret(client, db, customer):
    resp = client.put(f"/api/v1/support/customers/{customer}/connectors", json={
        "channel": "slack", "enabled": True, "signing_secret": "shhh-secret",
        "config": {"keywords": ["urgent"]},
    })
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["has_signing_secret"] is True
    assert body["status"] == "connected"
    assert body["enabled"] is True
    assert "/connectors/slack/events/" in body["webhook_url"]
    assert "signing_secret" not in body  # never leak plaintext

    # Encrypted at rest, decrypts back to original.
    c = db.query(SupportConnector).filter(SupportConnector.customer_id == customer).first()
    assert c.signing_secret_enc and c.signing_secret_enc != "shhh-secret"
    assert connector_config.signing_secret(c) == "shhh-secret"


def test_token_routed_slack_creates_ticket_for_customer(client, db, customer):
    client.put(f"/api/v1/support/customers/{customer}/connectors", json={
        "channel": "slack", "enabled": True, "signing_secret": "sec1",
    })
    c = db.query(SupportConnector).filter(SupportConnector.customer_id == customer).first()
    token = c.webhook_token

    raw = json.dumps(_slack_message("the export is broken", msg_id="tok-1")).encode()
    ts, sig = _sign("sec1", raw)
    resp = client.post(f"/api/v1/connectors/slack/events/{token}", content=raw,
                       headers={"X-Slack-Request-Timestamp": ts, "X-Slack-Signature": sig})
    assert resp.status_code == 200
    t = db.query(SupportTicket).filter(SupportTicket.source_message_id == "tok-1").first()
    assert t is not None
    assert str(t.customer_id) == str(customer)  # attributed to the right tenant


def test_unknown_token_404(client, db):
    raw = json.dumps(_slack_message("broken")).encode()
    ts, sig = _sign("whatever", raw)
    resp = client.post("/api/v1/connectors/slack/events/nope-token", content=raw,
                       headers={"X-Slack-Request-Timestamp": ts, "X-Slack-Signature": sig})
    assert resp.status_code == 404


def test_disabled_connector_404(client, db, customer):
    client.put(f"/api/v1/support/customers/{customer}/connectors", json={
        "channel": "slack", "enabled": False, "signing_secret": "sec2",
    })
    c = db.query(SupportConnector).filter(SupportConnector.customer_id == customer).first()
    raw = json.dumps(_slack_message("broken")).encode()
    ts, sig = _sign("sec2", raw)
    resp = client.post(f"/api/v1/connectors/slack/events/{c.webhook_token}", content=raw,
                       headers={"X-Slack-Request-Timestamp": ts, "X-Slack-Signature": sig})
    assert resp.status_code == 404


def test_per_connector_keywords_override(client, db, customer):
    # Only "urgent" counts for this customer — the default keyword "broken" must NOT match.
    client.put(f"/api/v1/support/customers/{customer}/connectors", json={
        "channel": "slack", "enabled": True, "signing_secret": "sec3",
        "config": {"keywords": ["urgent"]},
    })
    c = db.query(SupportConnector).filter(SupportConnector.customer_id == customer).first()
    token = c.webhook_token

    # "broken" → not an issue under this connector's override.
    raw = json.dumps(_slack_message("this is broken", msg_id="ov-1")).encode()
    ts, sig = _sign("sec3", raw)
    client.post(f"/api/v1/connectors/slack/events/{token}", content=raw,
                headers={"X-Slack-Request-Timestamp": ts, "X-Slack-Signature": sig})
    assert db.query(SupportTicket).filter(SupportTicket.source_message_id == "ov-1").count() == 0

    # "urgent" → issue.
    raw = json.dumps(_slack_message("this is urgent", msg_id="ov-2")).encode()
    ts, sig = _sign("sec3", raw)
    client.post(f"/api/v1/connectors/slack/events/{token}", content=raw,
                headers={"X-Slack-Request-Timestamp": ts, "X-Slack-Signature": sig})
    assert db.query(SupportTicket).filter(SupportTicket.source_message_id == "ov-2").count() == 1
