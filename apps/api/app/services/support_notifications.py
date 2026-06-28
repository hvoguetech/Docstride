"""Customer-support outbound notifications (FR-5) — ack replies from the dedup outcome.

Idempotent via the send-ledger (SupportNotification.dedup_key). The dedup decision
selects the template (PRD appendix A): A1 new, A2 same-customer dup, A3 cross-customer
link, A4 review. Dispatch posts back to the originating Slack thread (per-customer bot
token); email is stubbed pending a provider. Cross-customer acks (A3) reference only
the shared issue — never another customer's identity (FR-3.2).

(Distinct from services/notifications.py, which is gpm's assignment notifications.)"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional

import httpx
from sqlalchemy.orm import Session

from ..core.config import settings
from ..models.support import SupportTicket, SupportConnector, SupportNotification, SupportCustomer
from . import connector_config
from . import slack_install

logger = logging.getLogger(__name__)

_DECISION_TEMPLATE = {
    "new": "A1",
    "same_customer_dup": "A2",
    "cross_customer_link": "A3",
    "review": "A4",
}


def _ref(ticket: SupportTicket) -> str:
    return str(ticket.id)[:8]


def render_ack(template: str, ticket: SupportTicket,
               overrides: Optional[dict] = None) -> tuple[Optional[str], str]:
    """Return (subject, body). Concise chat-friendly bodies; subject used for email.

    ``overrides`` is the customer's per-template text ({"A1": "...{ref}...{summary}..."}).
    When a template is overridden, {ref} and {summary} placeholders are substituted."""
    summary = ticket.subject or (ticket.body_normalized or "")[:80]
    if overrides and overrides.get(template):
        body = (overrides[template].replace("{ref}", _ref(ticket)).replace("{summary}", summary))
        return (f"Update on your request: {summary}", body)
    if template == "A2":  # duplicate of the customer's own issue
        return (f"You've already reported this — {summary}",
                f"🔁 Looks like you've already reported this — no new ticket created.\n"
                f"*Existing:* {_ref(ticket)} — {summary}\n"
                f"_Reply if this is actually something different._")
    if template == "A3":  # linked to a known issue reported by others
        return (f"We've linked your report to a known issue — {summary}",
                f"🔗 We've linked your report to a known issue we're already working on.\n"
                f"*Reference:* {_ref(ticket)} — {summary}\n"
                f"You'll get updates automatically.")
    if template == "A4":  # low confidence / under review
        return (f"We've received your report — {summary}",
                f"⏳ Thanks — we've received your report and it's being reviewed. "
                f"You'll get a confirmation with your ticket reference shortly.")
    # A1 — new ticket created (default / fail-open)
    return (f"We've received your request: {summary}",
            f"✅ Got it — we've logged your issue.\n"
            f"*Ticket:* {_ref(ticket)} — {summary}\n"
            f"_Reply in this thread to add details._")


def enqueue_ack(db: Session, ticket: SupportTicket) -> Optional[SupportNotification]:
    """Create the ack ledger row (idempotent) and enqueue the send task."""
    dedup_key = f"ack:{ticket.id}"
    existing = (
        db.query(SupportNotification)
        .filter(SupportNotification.dedup_key == dedup_key)
        .first()
    )
    if existing is not None:
        return existing  # already enqueued/sent — never double-send

    # Per-customer ack control: skip entirely when the client has acks disabled.
    customer = (db.query(SupportCustomer).filter(SupportCustomer.id == ticket.customer_id).first()
                if ticket.customer_id else None)
    if customer is not None and not customer.acks_enabled:
        return None

    template = _DECISION_TEMPLATE.get(ticket.dedup_decision or "new", "A1")
    channel = "slack" if ticket.channel == "slack" else "email"
    recipient = (
        str((ticket.raw_meta or {}).get("channel_id") or "")
        if channel == "slack" else (ticket.reporter_external_id or "")
    )
    subject, body = render_ack(template, ticket,
                               overrides=(customer.ack_templates if customer else None))

    notif = SupportNotification(
        ticket_id=ticket.id, customer_id=ticket.customer_id, channel=channel,
        recipient=recipient, template=template, dedup_key=dedup_key,
        subject=subject, body=body, status="pending",
    )
    db.add(notif)
    db.commit()
    db.refresh(notif)

    try:
        from ..tasks.support_tasks import send_notification
        send_notification.delay(str(notif.id))
    except Exception:
        logger.warning("could not enqueue send for notification %s", notif.id, exc_info=True)
    return notif


# --- dispatch (channel senders) ------------------------------------------------

def _slack_bot_token(db: Session, ticket: SupportTicket) -> Optional[str]:
    """Bot token for posting acks: the workspace's Slack install (OAuth model) first,
    then a legacy per-connector token, then the env default."""
    if ticket.customer_id:
        customer = (db.query(SupportCustomer)
                    .filter(SupportCustomer.id == ticket.customer_id).first())
        if customer is not None and customer.workspace_id:
            tok = slack_install.bot_token_for_workspace(db, customer.workspace_id)
            if tok:
                return tok
        connector = (
            db.query(SupportConnector)
            .filter(SupportConnector.customer_id == ticket.customer_id,
                    SupportConnector.channel == "slack")
            .first()
        )
        if connector is not None:
            tok = connector_config.bot_token(connector)
            if tok:
                return tok
    return settings.SLACK_BOT_TOKEN


def _send_slack(token: str, channel_id: str, thread_ts: Optional[str], text: str) -> tuple[bool, Optional[str]]:
    """Post a threaded reply via chat.postMessage. Returns (ok, error)."""
    payload = {"channel": channel_id, "text": text}
    if thread_ts:
        payload["thread_ts"] = thread_ts
    try:
        resp = httpx.post("https://slack.com/api/chat.postMessage", json=payload,
                          headers={"Authorization": f"Bearer {token}"}, timeout=10.0)
        data = resp.json()
        return (bool(data.get("ok")), None if data.get("ok") else data.get("error"))
    except httpx.HTTPError as e:
        return False, str(e)


def dispatch(db: Session, notification: SupportNotification) -> None:
    """Send one notification and record the outcome on its ledger row (idempotent)."""
    if notification.status != "pending":
        return  # already handled

    ticket = db.query(SupportTicket).filter(SupportTicket.id == notification.ticket_id).first()
    if ticket is None:
        notification.status = "failed"
        notification.error = "ticket missing"
        db.commit()
        return

    if notification.channel == "slack":
        token = _slack_bot_token(db, ticket)
        channel_id = (ticket.raw_meta or {}).get("channel_id")
        if not token or not channel_id:
            notification.status = "skipped"
            notification.error = "no slack bot token or channel"
        else:
            meta = ticket.raw_meta or {}
            ok, err = _send_slack(token, channel_id, meta.get("thread_ts") or meta.get("ts"),
                                  notification.body)
            notification.status = "sent" if ok else "failed"
            notification.error = err
            if ok:
                notification.sent_at = datetime.now(timezone.utc)
    else:  # email — provider not wired yet
        notification.status = "skipped"
        notification.error = "email provider not configured"

    db.commit()
