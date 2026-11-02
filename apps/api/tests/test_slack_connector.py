"""Slack Events API endpoint — signature, handshake, ingest, loop-safety, idempotency."""

import hashlib
import hmac
import json
import time

import pytest

from app.core.config import settings
from app.models.support import SupportTicket

SECRET = "slack_test_signing_secret"


@pytest.fixture(autouse=True)
def _configure(monkeypatch):
    monkeypatch.setattr(settings, "SLACK_SIGNING_SECRET", SECRET)


@pytest.fixture()
def mapped_channel(db, support_ws, monkeypatch):
    """The app-level endpoint only ingests messages from an installed workspace's mapped channel
    (team_id → install, channel → a client's connector). Map the test channel to a client."""
    from app.models.support import SupportCustomer
    from app.services import slack_install
    customer = SupportCustomer(name="Acme", workspace_id=support_ws.id)
    db.add(customer)
    db.flush()
    monkeypatch.setattr(slack_install, "resolve_customer_by_team_channel", lambda db, team, channel: customer)
    return customer


def _post(client, payload: dict, *, secret=SECRET, ts=None):
    raw = json.dumps(payload).encode()
    ts = ts or str(int(time.time()))
    base = b"v0:" + ts.encode() + b":" + raw
    sig = "v0=" + hmac.new(secret.encode(), base, hashlib.sha256).hexdigest()
    return client.post("/api/v1/connectors/slack/events", content=raw, headers={
        "X-Slack-Request-Timestamp": ts, "X-Slack-Signature": sig,
        "Content-Type": "application/json",
    })


def _message(text, msg_id="cmid-1", **over):
    ev = {"type": "message", "user": "U1", "text": text, "channel": "C1",
          "ts": "1700000000.0001", "client_msg_id": msg_id}
    ev.update(over)
    return {"type": "event_callback", "team_id": "T1", "event_id": "Ev1", "event": ev}


def test_url_verification_handshake(client):
    resp = _post(client, {"type": "url_verification", "challenge": "xyz"})
    assert resp.status_code == 200
    assert resp.json()["challenge"] == "xyz"


def test_invalid_signature_rejected(client):
    resp = _post(client, _message("the app is broken"), secret="wrong-secret")
    assert resp.status_code == 401


def test_not_configured_returns_503(client, monkeypatch):
    monkeypatch.setattr(settings, "SLACK_SIGNING_SECRET", None)
    resp = _post(client, _message("broken"))
    assert resp.status_code == 503


def test_message_creates_ticket(client, db, mapped_channel):
    resp = _post(client, _message("the export is broken", msg_id="m-100"))
    assert resp.status_code == 200
    t = db.query(SupportTicket).filter(SupportTicket.source_message_id == "m-100").first()
    assert t is not None and t.channel == "slack"


def test_bot_message_ignored(client, db):
    resp = _post(client, _message("broken", msg_id="bot-1", bot_id="B1"))
    assert resp.status_code == 200
    assert db.query(SupportTicket).filter(SupportTicket.source_message_id == "bot-1").count() == 0


def test_subtype_ignored(client, db):
    resp = _post(client, _message("broken", msg_id="edit-1", subtype="message_changed"))
    assert resp.status_code == 200
    assert db.query(SupportTicket).filter(SupportTicket.source_message_id == "edit-1").count() == 0


def test_slack_retry_is_idempotent(client, db, mapped_channel):
    _post(client, _message("the dashboard is broken", msg_id="retry-1"))
    _post(client, _message("the dashboard is broken", msg_id="retry-1"))  # Slack redelivery
    assert db.query(SupportTicket).filter(SupportTicket.source_message_id == "retry-1").count() == 1
