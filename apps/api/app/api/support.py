"""Customer-support connector + ticket APIs.

* ``connectors_router`` (/api/v1/connectors) — inbound webhooks from Slack/Gmail.
  Per-customer routing via a webhook token in the URL; authenticated by the
  connector's own provider signature, NOT user auth.
* ``support_router`` (/api/v1/support) — customer + connector config (user-authed,
  for the Settings UI) and ticket reads.
"""

import json
import logging
import secrets as _secrets

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status, Query
from sqlalchemy.orm import Session

from ..core.config import settings
from ..core.database import get_db
from ..core.crypto import encrypt_secret
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..models.user import User
from ..models.repository import Repository
from ..models.issue import Issue
from ..models.support import SupportTicket, SupportCustomer, SupportConnector
from ..core.access import ensure_repo_access
from ..schemas.support import (
    SupportTicketResponse,
    SupportCustomerCreate,
    SupportCustomerResponse,
    ConnectorUpsert,
    ConnectorResponse,
    PromoteTicketRequest,
    PromoteTicketResponse,
)
from ..services.support_intake import ingest_event
from ..services import connector_config
from ..services.connectors import slack as slack_connector
from ..services.connectors import gmail as gmail_connector

logger = logging.getLogger(__name__)

connectors_router = APIRouter()
support_router = APIRouter()


def _connector_response(c: SupportConnector) -> ConnectorResponse:
    path = (f"{settings.API_V1_STR}/connectors/slack/events/{c.webhook_token}"
            if c.channel == "slack"
            else f"{settings.API_V1_STR}/connectors/{c.channel}/push/{c.webhook_token}")
    return ConnectorResponse(
        id=c.id, customer_id=c.customer_id, channel=c.channel, enabled=c.enabled,
        webhook_url=path,
        has_signing_secret=bool(c.signing_secret_enc),
        has_bot_token=bool(c.bot_token_enc),
        routing_ref=c.routing_ref, config=c.config, status=c.status,
        last_verified_at=c.last_verified_at, created_at=c.created_at, updated_at=c.updated_at,
    )


# --------------------------------------------------------------------------- #
# Inbound: Slack (Events API) — per-customer via webhook token
# --------------------------------------------------------------------------- #

async def _handle_slack(request: Request, db: Session, connector: SupportConnector | None,
                        signing_secret: str | None, customer_id, cfg: dict):
    if not signing_secret:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail="Slack connector not configured")
    raw = await request.body()
    if not slack_connector.verify_signature(request.headers, raw, signing_secret):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid Slack signature")
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="invalid JSON")
    if payload.get("type") == "url_verification":
        return {"challenge": payload.get("challenge")}
    event = slack_connector.parse_event(payload)
    if event is not None:
        try:
            ingest_event(db, event, customer_id=customer_id, cfg=cfg)
        except Exception:
            logger.exception("slack intake failed for event %s", payload.get("event_id"))
    return Response(status_code=200)


@connectors_router.post("/slack/events/{webhook_token}")
async def slack_events_for_customer(webhook_token: str, request: Request, db: Session = Depends(get_db)):
    """Per-customer Slack endpoint — routes by token, verifies with that customer's secret."""
    connector = connector_config.resolve_by_token(db, "slack", webhook_token)
    if connector is None or not connector.enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="connector not found or disabled")
    return await _handle_slack(
        request, db, connector,
        connector_config.signing_secret(connector),
        connector.customer_id,
        connector_config.classifier_cfg(connector),
    )


@connectors_router.post("/slack/events")
async def slack_events_default(request: Request, db: Session = Depends(get_db)):
    """Single-tenant/dev Slack endpoint backed by env config (no customer attribution)."""
    return await _handle_slack(request, db, None, settings.SLACK_SIGNING_SECRET, None, {})


# --------------------------------------------------------------------------- #
# Inbound: Gmail (Pub/Sub push) — per-customer via webhook token
# --------------------------------------------------------------------------- #

@connectors_router.post("/gmail/push/{webhook_token}")
async def gmail_push_for_customer(webhook_token: str, request: Request, db: Session = Depends(get_db)):
    connector = connector_config.resolve_by_token(db, "gmail", webhook_token)
    if connector is None or not connector.enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="connector not found or disabled")
    body = await request.json()
    notification = gmail_connector.decode_pubsub_push(body)
    if notification is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="invalid Pub/Sub envelope")
    # TODO(fetch): use this connector's stored OAuth token → history.list → messages.get
    #              → gmail_connector.parse_message → ingest_event(customer_id=connector.customer_id).
    logger.info("gmail push (customer=%s): %s historyId=%s",
                connector.customer_id, notification.get("emailAddress"), notification.get("historyId"))
    return Response(status_code=204)


# --------------------------------------------------------------------------- #
# Config (user-authed) — customers + connectors for the Settings UI
# --------------------------------------------------------------------------- #

@support_router.get("/customers", response_model=list[SupportCustomerResponse])
async def list_customers(db: Session = Depends(get_db),
                         current_user: User = Depends(get_current_user_or_api_key)):
    rows = db.query(SupportCustomer).order_by(SupportCustomer.created_at.desc()).all()
    return [SupportCustomerResponse.from_orm(r) for r in rows]


@support_router.post("/customers", response_model=SupportCustomerResponse,
                     status_code=status.HTTP_201_CREATED)
async def create_customer(data: SupportCustomerCreate, db: Session = Depends(get_db),
                          current_user: User = Depends(get_current_user)):
    customer = SupportCustomer(name=data.name, external_ref=data.external_ref)
    db.add(customer)
    db.commit()
    db.refresh(customer)
    return SupportCustomerResponse.from_orm(customer)


def _get_customer_or_404(db: Session, customer_id: str) -> SupportCustomer:
    c = db.query(SupportCustomer).filter(SupportCustomer.id == customer_id).first()
    if not c:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Customer not found")
    return c


@support_router.get("/customers/{customer_id}/connectors", response_model=list[ConnectorResponse])
async def list_connectors(customer_id: str, db: Session = Depends(get_db),
                          current_user: User = Depends(get_current_user_or_api_key)):
    _get_customer_or_404(db, customer_id)
    rows = db.query(SupportConnector).filter(SupportConnector.customer_id == customer_id).all()
    return [_connector_response(c) for c in rows]


@support_router.put("/customers/{customer_id}/connectors", response_model=ConnectorResponse)
async def upsert_connector(customer_id: str, data: ConnectorUpsert, db: Session = Depends(get_db),
                           current_user: User = Depends(get_current_user)):
    """Create or update the customer's connector for a channel. Secrets are encrypted;
    a webhook token is minted on first create and shown back as a URL to paste into
    Slack/Google."""
    _get_customer_or_404(db, customer_id)
    connector = (
        db.query(SupportConnector)
        .filter(SupportConnector.customer_id == customer_id, SupportConnector.channel == data.channel)
        .first()
    )
    if connector is None:
        connector = SupportConnector(
            customer_id=customer_id, channel=data.channel,
            webhook_token=_secrets.token_urlsafe(24),
        )
        db.add(connector)

    if data.enabled is not None:
        connector.enabled = data.enabled
    if data.signing_secret is not None:
        connector.signing_secret_enc = encrypt_secret(data.signing_secret) if data.signing_secret else None
    if data.bot_token is not None:
        connector.bot_token_enc = encrypt_secret(data.bot_token) if data.bot_token else None
    if data.routing_ref is not None:
        connector.routing_ref = data.routing_ref
    if data.config is not None:
        connector.config = data.config

    # Status: connected once a verifying secret exists (Slack) / oauth (gmail).
    if connector.channel == "slack":
        connector.status = "connected" if connector.signing_secret_enc else "not_configured"
    else:
        connector.status = "connected" if connector.oauth_token_enc else "not_configured"

    db.commit()
    db.refresh(connector)
    return _connector_response(connector)


@support_router.delete("/customers/{customer_id}/connectors/{connector_id}",
                       status_code=status.HTTP_204_NO_CONTENT)
async def delete_connector(customer_id: str, connector_id: str, db: Session = Depends(get_db),
                           current_user: User = Depends(get_current_user)):
    c = (db.query(SupportConnector)
         .filter(SupportConnector.id == connector_id, SupportConnector.customer_id == customer_id)
         .first())
    if not c:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Connector not found")
    db.delete(c)
    db.commit()


# --------------------------------------------------------------------------- #
# Tickets (read)
# --------------------------------------------------------------------------- #

@support_router.post("/tickets/{ticket_id}/promote", response_model=PromoteTicketResponse)
async def promote_ticket(ticket_id: str, data: PromoteTicketRequest, db: Session = Depends(get_db),
                         current_user: User = Depends(get_current_user)):
    """Promote a support ticket into a tracked gpm Issue(type='ticket') in the chosen
    repo. Human-driven (the promoter becomes the issue author — accountability). The
    external reporter stays recorded on the support ticket. Idempotent: re-promoting
    returns the existing issue."""
    ticket = db.query(SupportTicket).filter(SupportTicket.id == ticket_id).first()
    if not ticket:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found")

    if ticket.promoted_issue_id:
        issue = db.query(Issue).filter(Issue.id == ticket.promoted_issue_id).first()
        if issue:
            return PromoteTicketResponse(ticket_id=ticket.id, issue_id=issue.id,
                                         issue_number=issue.number, repo=data.repo,
                                         already_promoted=True)

    repository = (
        db.query(Repository).join(User, Repository.owner_id == User.id)
        .filter(User.username == data.owner, Repository.name == data.repo).first()
    )
    if not repository:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")
    ensure_repo_access(repository, current_user, db)

    max_number = (db.query(Issue.number).filter(Issue.repository_id == repository.id)
                  .order_by(Issue.number.desc()).first())
    next_number = (max_number[0] if max_number else 0) + 1

    title = (ticket.subject or ticket.body_normalized or "Support ticket")[:255]
    body = (
        f"{ticket.body_normalized}\n\n---\n"
        f"_Promoted from {ticket.channel} support ticket "
        f"(reporter: {ticket.reporter_display or ticket.reporter_external_id or 'unknown'})._"
    )
    issue = Issue(
        repository_id=repository.id, number=next_number, title=title, body=body,
        type="ticket", author_id=current_user.id, created_via="human",
    )
    db.add(issue)
    db.flush()
    ticket.promoted_issue_id = issue.id
    db.commit()
    db.refresh(issue)
    return PromoteTicketResponse(ticket_id=ticket.id, issue_id=issue.id,
                                 issue_number=issue.number, repo=data.repo)


@support_router.get("/tickets", response_model=list[SupportTicketResponse])
async def list_support_tickets(
    customer_id: str | None = Query(None),
    channel: str | None = Query(None, pattern="^(slack|gmail|teams|manual)$"),
    status_filter: str | None = Query(None, alias="status"),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """List ingested support tickets (newest first)."""
    q = db.query(SupportTicket)
    if customer_id:
        q = q.filter(SupportTicket.customer_id == customer_id)
    if channel:
        q = q.filter(SupportTicket.channel == channel)
    if status_filter:
        q = q.filter(SupportTicket.status == status_filter)
    rows = q.order_by(SupportTicket.created_at.desc()).limit(limit).all()
    return [SupportTicketResponse.from_orm(r) for r in rows]
