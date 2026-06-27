"""Gmail connector — Pub/Sub decode, MIME→IssueEvent parsing, and ingest."""

import base64
import json

from app.models.support import SupportTicket
from app.services.connectors import gmail as gmail_connector
from app.services import support_intake


def _b64url(s: str) -> str:
    return base64.urlsafe_b64encode(s.encode()).decode().rstrip("=")


def test_decode_pubsub_push():
    inner = {"emailAddress": "cx@acme.com", "historyId": "12345"}
    envelope = {"message": {"data": base64.b64encode(json.dumps(inner).encode()).decode()}}
    out = gmail_connector.decode_pubsub_push(envelope)
    assert out == inner


def test_decode_pubsub_push_bad_envelope():
    assert gmail_connector.decode_pubsub_push({"message": {}}) is None


def _gmail_message(body_text, subject="CSV export broken", sender="Jane Doe <jane@acme.com>", mid="g-1"):
    return {
        "id": mid,
        "threadId": "th-1",
        "snippet": "snippet",
        "payload": {
            "mimeType": "multipart/alternative",
            "headers": [
                {"name": "From", "value": sender},
                {"name": "Subject", "value": subject},
            ],
            "parts": [
                {"mimeType": "text/plain", "body": {"data": _b64url(body_text)}},
                {"mimeType": "text/html", "body": {"data": _b64url("<p>html</p>")}},
            ],
        },
    }


def test_parse_message_extracts_fields():
    ev = gmail_connector.parse_message(_gmail_message("The CSV export times out on large reports."))
    assert ev.channel == "gmail"
    assert ev.source_message_id == "g-1"
    assert ev.reporter_external_id == "jane@acme.com"
    assert ev.subject == "CSV export broken"
    assert "CSV export times out" in ev.body


def test_parse_message_strips_quotes():
    body = "My new problem here.\n\nOn Tue, Someone <x@y.com> wrote:\n> old quoted reply"
    ev = gmail_connector.parse_message(_gmail_message(body, mid="g-2"))
    assert "My new problem here." in ev.body
    assert "old quoted reply" not in ev.body


def test_gmail_ingest_creates_ticket(db):
    ev = gmail_connector.parse_message(_gmail_message("login is failing with a 500", mid="g-3"))
    res = support_intake.ingest_event(db, ev)
    assert res.created is True
    t = db.query(SupportTicket).filter(SupportTicket.source_message_id == "g-3").first()
    assert t is not None and t.channel == "gmail" and t.subject == "CSV export broken"
