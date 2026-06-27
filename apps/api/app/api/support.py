"""Customer-support connector + ticket APIs.

* ``connectors_router`` (/api/v1/connectors) — inbound webhooks from Slack/Gmail.
  Per-customer routing via a webhook token in the URL; authenticated by the
  connector's own provider signature, NOT user auth.
* ``support_router`` (/api/v1/support) — customer + connector config (user-authed,
  for the Settings UI) and ticket reads.
"""

import json
import logging
import re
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
from ..models.support import SupportTicket, SupportCustomer, SupportConnector, SupportCustomerMember
from ..core.access import ensure_repo_access
from ..schemas.support import (
    SupportTicketResponse,
    SupportCustomerCreate,
    SupportCustomerResponse,
    ConnectorUpsert,
    ConnectorResponse,
    PromoteTicketRequest,
    PromoteTicketResponse,
    TicketStatusUpdate,
    KbQueryResponse,
    CustomerMemberAdd,
    CustomerMemberResponse,
)
from ..services.support_intake import ingest_event
from ..services import connector_config
from ..services import onyx
from ..services import support_access
from ..services.connectors import slack as slack_connector
from ..services.connectors import gmail as gmail_connector

logger = logging.getLogger(__name__)

connectors_router = APIRouter()
support_router = APIRouter()


def _derive_username(email: str, db: Session) -> str:
    """A unique username (≤20 chars) from an email local-part."""
    base = re.sub(r"[^a-z0-9_-]", "", email.split("@")[0].lower())[:16] or "client"
    candidate, i = base, 0
    while db.query(User).filter(User.username == candidate).first() is not None:
        i += 1
        suffix = str(i)
        candidate = base[: 20 - len(suffix)] + suffix
    return candidate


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
# Config + tickets (user-authed) — all under /workspaces/{slug}/support
# --------------------------------------------------------------------------- #

def _customer_in_ws_or_404(db: Session, workspace, customer_id) -> SupportCustomer:
    c = (
        db.query(SupportCustomer)
        .filter(SupportCustomer.id == customer_id, SupportCustomer.workspace_id == workspace.id)
        .first()
    )
    if not c:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Customer not found")
    return c


def _ticket_in_ws_or_404(db: Session, workspace, ticket_id) -> SupportTicket:
    t = (
        db.query(SupportTicket)
        .join(SupportCustomer, SupportCustomer.id == SupportTicket.customer_id)
        .filter(SupportTicket.id == ticket_id, SupportCustomer.workspace_id == workspace.id)
        .first()
    )
    if not t:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found")
    return t


@support_router.get("/customers", response_model=list[SupportCustomerResponse])
async def list_customers(slug: str, db: Session = Depends(get_db),
                         current_user: User = Depends(get_current_user_or_api_key)):
    """Staff: all client accounts in this workspace. Client: only the account(s) they belong to."""
    ws = support_access.get_workspace_or_404(db, slug)
    support_access.require_access(db, current_user, ws)
    q = db.query(SupportCustomer).filter(SupportCustomer.workspace_id == ws.id)
    if not support_access.is_workspace_staff(db, current_user, ws):
        q = q.filter(SupportCustomer.id.in_(support_access.client_customer_ids(db, current_user, ws)))
    rows = q.order_by(SupportCustomer.created_at.desc()).all()
    return [SupportCustomerResponse.from_orm(r) for r in rows]


@support_router.post("/customers", response_model=SupportCustomerResponse,
                     status_code=status.HTTP_201_CREATED)
async def create_customer(slug: str, data: SupportCustomerCreate, db: Session = Depends(get_db),
                          current_user: User = Depends(get_current_user)):
    ws = support_access.get_workspace_or_404(db, slug)
    support_access.require_staff(db, current_user, ws)
    customer = SupportCustomer(name=data.name, external_ref=data.external_ref, workspace_id=ws.id)
    db.add(customer)
    db.commit()
    db.refresh(customer)
    return SupportCustomerResponse.from_orm(customer)


@support_router.get("/customers/{customer_id}/members", response_model=list[CustomerMemberResponse])
async def list_customer_members(slug: str, customer_id: str, db: Session = Depends(get_db),
                                current_user: User = Depends(get_current_user)):
    ws = support_access.get_workspace_or_404(db, slug)
    support_access.require_staff(db, current_user, ws)
    _customer_in_ws_or_404(db, ws, customer_id)
    rows = db.query(SupportCustomerMember).filter(
        SupportCustomerMember.customer_id == customer_id).all()
    return [
        CustomerMemberResponse(
            customer_id=m.customer_id, user_id=m.user_id,
            username=getattr(m.user, "username", None), email=getattr(m.user, "email", None),
            created_at=m.created_at,
        )
        for m in rows
    ]


@support_router.post("/customers/{customer_id}/members", response_model=CustomerMemberResponse,
                     status_code=status.HTTP_201_CREATED)
async def add_customer_member(slug: str, customer_id: str, data: CustomerMemberAdd,
                             db: Session = Depends(get_db),
                             current_user: User = Depends(get_current_user)):
    """Staff: link a client login user to this account (scoping them to its tickets).

    Links an existing user (by username or email); if none exists and an email was
    given, provisions an OAuth-ready login — the client signs in with Google using
    that email (all clients have a business domain, so they also get their own
    domain workspace; this account is where they're a support client)."""
    ws = support_access.get_workspace_or_404(db, slug)
    support_access.require_staff(db, current_user, ws)
    _customer_in_ws_or_404(db, ws, customer_id)

    user = (
        db.query(User)
        .filter((User.username == data.user) | (User.email == data.user))
        .first()
    )
    created_user = False
    if not user:
        if "@" not in data.user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No such user. Provide an email address to provision a new client login.",
            )
        user = User(
            username=_derive_username(data.user, db),
            email=data.user.strip().lower(),
            password_hash=None,          # OAuth-only — they sign in with Google
            user_type="human",
        )
        db.add(user)
        db.flush()
        created_user = True

    existing = db.query(SupportCustomerMember).filter(
        SupportCustomerMember.customer_id == customer_id,
        SupportCustomerMember.user_id == user.id,
    ).first()
    if existing is None:
        existing = SupportCustomerMember(customer_id=customer_id, user_id=user.id)
        db.add(existing)
    db.commit()
    db.refresh(existing)
    return CustomerMemberResponse(
        customer_id=existing.customer_id, user_id=existing.user_id,
        username=user.username, email=user.email, created_at=existing.created_at,
        created_user=created_user,
    )


@support_router.delete("/customers/{customer_id}/members/{user_id}",
                       status_code=status.HTTP_204_NO_CONTENT)
async def remove_customer_member(slug: str, customer_id: str, user_id: str,
                                db: Session = Depends(get_db),
                                current_user: User = Depends(get_current_user)):
    ws = support_access.get_workspace_or_404(db, slug)
    support_access.require_staff(db, current_user, ws)
    _customer_in_ws_or_404(db, ws, customer_id)
    m = db.query(SupportCustomerMember).filter(
        SupportCustomerMember.customer_id == customer_id,
        SupportCustomerMember.user_id == user_id,
    ).first()
    if m:
        db.delete(m)
        db.commit()


@support_router.get("/customers/{customer_id}/connectors", response_model=list[ConnectorResponse])
async def list_connectors(slug: str, customer_id: str, db: Session = Depends(get_db),
                          current_user: User = Depends(get_current_user)):
    ws = support_access.get_workspace_or_404(db, slug)
    support_access.require_staff(db, current_user, ws)
    _customer_in_ws_or_404(db, ws, customer_id)
    rows = db.query(SupportConnector).filter(SupportConnector.customer_id == customer_id).all()
    return [_connector_response(c) for c in rows]


@support_router.put("/customers/{customer_id}/connectors", response_model=ConnectorResponse)
async def upsert_connector(slug: str, customer_id: str, data: ConnectorUpsert,
                           db: Session = Depends(get_db),
                           current_user: User = Depends(get_current_user)):
    """Create or update the customer's connector for a channel. Secrets encrypted; a
    webhook token is minted on first create and returned as a URL to paste into Slack/Google."""
    ws = support_access.get_workspace_or_404(db, slug)
    support_access.require_staff(db, current_user, ws)
    _customer_in_ws_or_404(db, ws, customer_id)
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

    if connector.channel == "slack":
        connector.status = "connected" if connector.signing_secret_enc else "not_configured"
    else:
        connector.status = "connected" if connector.oauth_token_enc else "not_configured"

    db.commit()
    db.refresh(connector)
    return _connector_response(connector)


@support_router.delete("/customers/{customer_id}/connectors/{connector_id}",
                       status_code=status.HTTP_204_NO_CONTENT)
async def delete_connector(slug: str, customer_id: str, connector_id: str,
                           db: Session = Depends(get_db),
                           current_user: User = Depends(get_current_user)):
    ws = support_access.get_workspace_or_404(db, slug)
    support_access.require_staff(db, current_user, ws)
    _customer_in_ws_or_404(db, ws, customer_id)
    c = (db.query(SupportConnector)
         .filter(SupportConnector.id == connector_id, SupportConnector.customer_id == customer_id)
         .first())
    if not c:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Connector not found")
    db.delete(c)
    db.commit()


@support_router.post("/tickets/{ticket_id}/promote", response_model=PromoteTicketResponse)
async def promote_ticket(slug: str, ticket_id: str, data: PromoteTicketRequest,
                         db: Session = Depends(get_db),
                         current_user: User = Depends(get_current_user)):
    """Promote a support ticket into a tracked gpm Issue(type='ticket'). Staff-only;
    the promoter becomes the issue author. Idempotent."""
    ws = support_access.get_workspace_or_404(db, slug)
    support_access.require_staff(db, current_user, ws)
    ticket = _ticket_in_ws_or_404(db, ws, ticket_id)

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


@support_router.patch("/tickets/{ticket_id}", response_model=SupportTicketResponse)
async def update_ticket_status(slug: str, ticket_id: str, data: TicketStatusUpdate,
                               db: Session = Depends(get_db),
                               current_user: User = Depends(get_current_user)):
    """Update a ticket's status. On → resolved, ingest into the customer's KnowledgeHub
    (Onyx) via the queue. Staff-only."""
    ws = support_access.get_workspace_or_404(db, slug)
    support_access.require_staff(db, current_user, ws)
    ticket = _ticket_in_ws_or_404(db, ws, ticket_id)
    became_resolved = data.status == "resolved" and ticket.status != "resolved"
    ticket.status = data.status
    db.commit()
    db.refresh(ticket)
    if became_resolved and ticket.customer_id is not None:
        try:
            from ..tasks.support_tasks import onyx_ingest_ticket
            onyx_ingest_ticket.delay(str(ticket.id))
        except Exception:
            logger.warning("could not enqueue onyx ingest for ticket %s", ticket.id, exc_info=True)
    return SupportTicketResponse.from_orm(ticket)


@support_router.get("/customers/{customer_id}/kb/query", response_model=KbQueryResponse)
async def kb_query(slug: str, customer_id: str, q: str = Query(..., min_length=1),
                   db: Session = Depends(get_db),
                   current_user: User = Depends(get_current_user_or_api_key)):
    """Query the customer's KnowledgeHub (Onyx). Staff of the workspace or a client of
    this account; retrieval isolated to this customer's document set (+ org)."""
    ws = support_access.get_workspace_or_404(db, slug)
    _customer_in_ws_or_404(db, ws, customer_id)
    support_access.require_customer_access(db, current_user, ws, customer_id)
    if not onyx.is_enabled():
        return KbQueryResponse(enabled=False)
    result = onyx.query(customer_id, q)
    if result is None:
        return KbQueryResponse(enabled=True, answer=None)
    return KbQueryResponse(enabled=True, answer=result.get("answer"), citations=result.get("citations") or [])


@support_router.get("/tickets", response_model=list[SupportTicketResponse])
async def list_support_tickets(
    slug: str,
    customer_id: str | None = Query(None),
    channel: str | None = Query(None, pattern="^(slack|gmail|teams|manual)$"),
    status_filter: str | None = Query(None, alias="status"),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Tickets in this workspace (newest first). Staff see all; a client sees only the
    tickets of the account(s) they belong to (the portal)."""
    ws = support_access.get_workspace_or_404(db, slug)
    support_access.require_access(db, current_user, ws)
    q = (
        db.query(SupportTicket)
        .join(SupportCustomer, SupportCustomer.id == SupportTicket.customer_id)
        .filter(SupportCustomer.workspace_id == ws.id)
    )
    if not support_access.is_workspace_staff(db, current_user, ws):
        scoped = support_access.client_customer_ids(db, current_user, ws)
        q = q.filter(SupportTicket.customer_id.in_(scoped))
    elif customer_id:
        q = q.filter(SupportTicket.customer_id == customer_id)
    if channel:
        q = q.filter(SupportTicket.channel == channel)
    if status_filter:
        q = q.filter(SupportTicket.status == status_filter)
    rows = q.order_by(SupportTicket.created_at.desc()).limit(limit).all()
    return [SupportTicketResponse.from_orm(r) for r in rows]
