"""Customer-support intake — classify a normalized event and create a ticket.

Channel-agnostic: connectors normalize inbound messages to an ``IssueEvent`` and
hand it here. Idempotent on ``(channel, source_message_id)`` so webhook redelivery
never duplicates a ticket.

The classifier is rule-based for now (designated support channel / explicit trigger
/ keyword match). It returns a structured verdict so an LLM classifier can replace
``classify`` later without touching the ingest flow. The dedup decision (FR-2.x)
also slots in here — see the TODO — once the dedup service exists.
"""

from __future__ import annotations

import logging
from typing import Optional

from sqlalchemy.orm import Session

from ..core.config import settings
from ..models.support import SupportTicket
from ..schemas.support import IssueEvent, IngestResult

logger = logging.getLogger(__name__)


def _keywords() -> list[str]:
    return [k.strip().lower() for k in (settings.SUPPORT_ISSUE_KEYWORDS or "").split(",") if k.strip()]


def _support_channel_ids() -> set[str]:
    return {c.strip() for c in (settings.SLACK_SUPPORT_CHANNELS or "").split(",") if c.strip()}


def classify(event: IssueEvent, cfg: Optional[dict] = None) -> tuple[str, str]:
    """Decide whether an inbound message is a support issue. Returns (classification, reason).

    ``cfg`` lets a per-customer connector override the rules (keywords/trigger/
    support_channels); falls back to the env defaults. classification ∈
    {issue, not_issue, low_confidence}. Precedence:
      1. explicit trigger token (e.g. "/issue") → issue (highest confidence)
      2. message in a designated support channel → issue
      3. keyword match → issue
      4. otherwise → not_issue
    """
    cfg = cfg or {}
    text = f"{event.subject or ''} {event.body or ''}".lower()
    trigger = str(cfg.get("trigger") or settings.SUPPORT_ISSUE_TRIGGER or "").strip().lower()
    keywords = cfg.get("keywords") if cfg.get("keywords") is not None else _keywords()
    support_channels = set(cfg.get("support_channels") or []) or _support_channel_ids()

    if trigger and trigger in text:
        return "issue", f"explicit trigger {trigger!r}"

    channel_id = str(event.raw_meta.get("channel_id") or "")
    if channel_id and channel_id in support_channels:
        return "issue", "posted in a designated support channel"

    matched = [k for k in (keywords or []) if k and k.lower() in text]
    if matched:
        return "issue", f"keyword match: {', '.join(matched[:3])}"

    return "not_issue", "no trigger, support channel, or keyword matched"


def ingest_event(
    db: Session,
    event: IssueEvent,
    *,
    customer_id=None,
    cfg: Optional[dict] = None,
) -> IngestResult:
    """Classify + (idempotently) create a support ticket from a normalized event.

    ``customer_id`` attributes the ticket to a tenant (set by per-customer
    connectors); ``cfg`` passes that connector's classifier overrides.
    """
    # Idempotency: one ticket per (channel, source_message_id).
    existing = (
        db.query(SupportTicket)
        .filter(
            SupportTicket.channel == event.channel,
            SupportTicket.source_message_id == event.source_message_id,
        )
        .first()
    )
    if existing is not None:
        return IngestResult(
            classification=existing.classification or "issue",
            created=False,
            idempotent_replay=True,
            ticket_id=existing.id,
            reason="already ingested",
        )

    classification, reason = classify(event, cfg)
    if classification == "not_issue":
        # Nothing persisted — connectors may still log/ack as appropriate.
        return IngestResult(classification=classification, created=False, reason=reason)

    # TODO(dedup): before creating, run the dedup service (embed → vector search →
    # adjudicate). New → create; same-customer dup → notify, no create; cross-customer
    # → link to parent. For now every issue creates a fresh ticket.
    ticket = SupportTicket(
        customer_id=customer_id,
        channel=event.channel,
        source_message_id=event.source_message_id,
        reporter_external_id=event.reporter_external_id,
        reporter_display=event.reporter_display,
        subject=event.subject,
        body_normalized=event.body,
        raw_meta=event.raw_meta or {},
        status="open",
        classification=classification,
    )
    db.add(ticket)
    db.commit()
    db.refresh(ticket)
    logger.info("support ticket %s created from %s msg %s (%s)",
                ticket.id, event.channel, event.source_message_id, reason)

    # Hand dedup off to the async queue (embed → ANN → adjudicate → link). Defensive:
    # a missing broker (e.g. in tests/dev without Redis) must never fail intake.
    try:
        from ..tasks.support_tasks import dedup_ticket
        dedup_ticket.delay(str(ticket.id))
    except Exception:
        logger.warning("could not enqueue dedup for ticket %s", ticket.id, exc_info=True)

    return IngestResult(
        classification=classification, created=True, ticket_id=ticket.id, reason=reason
    )
