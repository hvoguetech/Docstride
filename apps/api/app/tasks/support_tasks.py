"""Celery tasks for support intake — async, off the inbound request path."""

import logging

from ..celery_app import celery
from ..core.database import SessionLocal
from ..services.dedup import run_dedup

logger = logging.getLogger(__name__)


@celery.task(name="support.dedup_ticket", bind=True, max_retries=3, default_retry_delay=10)
def dedup_ticket(self, ticket_id: str):
    """Run duplicate detection for a freshly-created ticket, apply the verdict, then
    enqueue the customer ack (decision-aware template).

    Idempotent — re-running re-computes from the current candidates. Opens its own
    DB session (it runs in a worker, not the request)."""
    db = SessionLocal()
    try:
        result = run_dedup(db, ticket_id)
        logger.info("dedup ticket %s → %s", ticket_id, result.get("decision"))
        # Ack the customer with the template the dedup outcome selected (A1–A4).
        from ..models.support import SupportTicket
        from ..services.support_notifications import enqueue_ack
        ticket = db.query(SupportTicket).filter(SupportTicket.id == ticket_id).first()
        if ticket is not None:
            enqueue_ack(db, ticket)
        # Hand off to the triage pipeline (Understand → Impact → Route), which reuses
        # the dedup verdict we just set for the Known-Issue step.
        try:
            triage_ticket.delay(str(ticket_id))
        except Exception:
            logger.warning("could not enqueue triage for ticket %s", ticket_id, exc_info=True)
        return result
    except Exception as exc:  # transient (DB/LLM) → retry; permanent → give up after retries
        logger.exception("dedup task failed for %s", ticket_id)
        raise self.retry(exc=exc)
    finally:
        db.close()


@celery.task(name="support.triage_ticket", bind=True, max_retries=3, default_retry_delay=10)
def triage_ticket(self, ticket_id: str):
    """Run the triage pipeline (Understand → Impact → Route) and persist the analysis."""
    db = SessionLocal()
    try:
        from ..services.triage import run_triage
        result = run_triage(db, ticket_id)
        logger.info("triage ticket %s → %s", ticket_id, result)
        return result or {"skipped": True}
    except Exception as exc:
        logger.exception("triage task failed for %s", ticket_id)
        raise self.retry(exc=exc)
    finally:
        db.close()


@celery.task(name="support.onyx_ingest_ticket", bind=True, max_retries=3, default_retry_delay=20)
def onyx_ingest_ticket(self, ticket_id: str):
    """Ingest a resolved ticket into its customer's Onyx KnowledgeHub document set."""
    db = SessionLocal()
    try:
        from ..models.support import SupportTicket
        from ..services import onyx
        if not onyx.is_enabled():
            return {"skipped": True, "reason": "onyx disabled"}
        t = db.query(SupportTicket).filter(SupportTicket.id == ticket_id).first()
        if t is None or t.customer_id is None:
            return {"skipped": True, "reason": "ticket/customer missing"}
        ok = onyx.ingest_document(
            t.customer_id, doc_id=f"ticket-{t.id}",
            title=t.subject or (t.body_normalized or "")[:80],
            text=t.body_normalized or "",
            extra_metadata={"channel": t.channel, "status": t.status},
        )
        return {"ingested": ok}
    except Exception as exc:
        logger.exception("onyx ingest failed for %s", ticket_id)
        raise self.retry(exc=exc)
    finally:
        db.close()


@celery.task(name="support.send_notification", bind=True, max_retries=5, default_retry_delay=15)
def send_notification(self, notification_id: str):
    """Dispatch one outbound notification (idempotent via its ledger row)."""
    db = SessionLocal()
    try:
        from ..models.support import SupportNotification
        from ..services.support_notifications import dispatch
        notif = db.query(SupportNotification).filter(
            SupportNotification.id == notification_id
        ).first()
        if notif is None:
            return {"skipped": True, "reason": "notification missing"}
        dispatch(db, notif)
        return {"status": notif.status}
    except Exception as exc:
        logger.exception("send_notification failed for %s", notification_id)
        raise self.retry(exc=exc)
    finally:
        db.close()
