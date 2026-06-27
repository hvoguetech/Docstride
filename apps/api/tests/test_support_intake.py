"""Intake classifier + idempotent ticket creation (channel-agnostic core)."""

import pytest

from app.core.config import settings
from app.models.support import SupportTicket
from app.schemas.support import IssueEvent
from app.services import support_intake


def _evt(body, channel="slack", msg_id="m1", channel_id=None, subject=None):
    return IssueEvent(
        channel=channel, source_message_id=msg_id, reporter_external_id="U1",
        subject=subject, body=body, raw_meta={"channel_id": channel_id} if channel_id else {},
    )


def test_classify_keyword():
    cls, _ = support_intake.classify(_evt("the CSV export is broken for big reports"))
    assert cls == "issue"


def test_classify_trigger_precedence(monkeypatch):
    monkeypatch.setattr(settings, "SUPPORT_ISSUE_TRIGGER", "/issue")
    cls, reason = support_intake.classify(_evt("/issue please take a look"))
    assert cls == "issue"
    assert "trigger" in reason


def test_classify_support_channel(monkeypatch):
    monkeypatch.setattr(settings, "SLACK_SUPPORT_CHANNELS", "C999,C123")
    cls, reason = support_intake.classify(_evt("totally neutral text", channel_id="C123"))
    assert cls == "issue"
    assert "support channel" in reason


def test_classify_not_issue():
    cls, _ = support_intake.classify(_evt("thanks team, have a great weekend"))
    assert cls == "not_issue"


def test_ingest_creates_ticket(db):
    res = support_intake.ingest_event(db, _evt("login is broken — 500 error on submit", msg_id="abc"))
    assert res.created is True
    assert res.classification == "issue"
    t = db.query(SupportTicket).filter(SupportTicket.id == res.ticket_id).first()
    assert t is not None and t.body_normalized.startswith("login is broken")


def test_ingest_is_idempotent(db):
    e = _evt("the page errors out", msg_id="dup-1")
    first = support_intake.ingest_event(db, e)
    second = support_intake.ingest_event(db, e)
    assert first.created is True
    assert second.created is False and second.idempotent_replay is True
    assert db.query(SupportTicket).filter(SupportTicket.source_message_id == "dup-1").count() == 1


def test_ingest_not_issue_creates_nothing(db):
    res = support_intake.ingest_event(db, _evt("good morning everyone", msg_id="hi-1"))
    assert res.created is False
    assert res.classification == "not_issue"
    assert db.query(SupportTicket).filter(SupportTicket.source_message_id == "hi-1").count() == 0
