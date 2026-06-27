"""Ack notifications — template-by-decision, idempotent ledger, dispatch + skip."""

import pytest

from app.core.config import settings
from app.models.support import SupportTicket, SupportNotification
from app.services import support_notifications as notif


def _ticket(db, *, channel="slack", decision="new", msg="n-1", channel_id="C1"):
    t = SupportTicket(
        channel=channel, source_message_id=msg, body_normalized="the export is broken",
        status="open", dedup_decision=decision,
        raw_meta={"channel_id": channel_id, "ts": "1700.1"} if channel == "slack" else {},
    )
    db.add(t)
    db.flush()
    return t


@pytest.mark.parametrize("decision,template", [
    ("new", "A1"), ("same_customer_dup", "A2"),
    ("cross_customer_link", "A3"), ("review", "A4"),
])
def test_enqueue_ack_picks_template_by_decision(db, decision, template):
    t = _ticket(db, decision=decision, msg=f"n-{decision}")
    n = notif.enqueue_ack(db, t)
    assert n.template == template
    assert n.status == "pending"
    assert n.dedup_key == f"ack:{t.id}"


def test_enqueue_ack_is_idempotent(db):
    t = _ticket(db, msg="idem-1")
    a = notif.enqueue_ack(db, t)
    b = notif.enqueue_ack(db, t)
    assert a.id == b.id
    assert db.query(SupportNotification).filter(SupportNotification.ticket_id == t.id).count() == 1


def test_dispatch_slack_sends(db, monkeypatch):
    monkeypatch.setattr(settings, "SLACK_BOT_TOKEN", "xoxb-test")
    sent = {}
    monkeypatch.setattr(notif, "_send_slack",
                        lambda token, ch, thread, text: sent.update(ch=ch, thread=thread, text=text) or (True, None))
    t = _ticket(db, msg="disp-1")
    n = notif.enqueue_ack(db, t)
    notif.dispatch(db, n)
    assert n.status == "sent"
    assert sent["ch"] == "C1"
    assert sent["thread"] == "1700.1"          # threaded reply
    assert "logged your issue" in sent["text"]  # A1 body


def test_dispatch_slack_skipped_without_token(db, monkeypatch):
    monkeypatch.setattr(settings, "SLACK_BOT_TOKEN", None)
    t = _ticket(db, msg="disp-2")
    n = notif.enqueue_ack(db, t)
    notif.dispatch(db, n)
    assert n.status == "skipped"


def test_dispatch_email_skipped_pending_provider(db):
    t = _ticket(db, channel="gmail", msg="disp-3")
    t.reporter_external_id = "cx@acme.com"
    db.flush()
    n = notif.enqueue_ack(db, t)
    assert n.channel == "email"
    notif.dispatch(db, n)
    assert n.status == "skipped"


def test_dispatch_idempotent_after_sent(db, monkeypatch):
    monkeypatch.setattr(settings, "SLACK_BOT_TOKEN", "xoxb-test")
    calls = {"n": 0}
    def _fake(*a, **k):
        calls["n"] += 1
        return True, None
    monkeypatch.setattr(notif, "_send_slack", _fake)
    t = _ticket(db, msg="disp-4")
    n = notif.enqueue_ack(db, t)
    notif.dispatch(db, n)
    notif.dispatch(db, n)   # second call must be a no-op (already sent)
    assert calls["n"] == 1
