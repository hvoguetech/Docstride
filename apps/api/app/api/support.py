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
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status, Query
from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..core.config import settings
from ..core.database import get_db
from ..core.crypto import encrypt_secret
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..models.user import User
from ..models.repository import Repository
from ..models.issue import Issue, Label, IssuePriority, LabelColor
from ..models.workspace import Workspace
from ..models.support import SupportTicket, SupportCustomer, SupportConnector, SupportCustomerMember
from ..core.access import ensure_repo_access
from ..rbac.enforcer import get_user_workspace_slugs
from ..schemas.support import (
    SupportTicketResponse,
    SupportTicketCreate,
    SupportCustomerCreate,
    SupportCustomerResponse,
    MeSupportCustomerResponse,
    ConnectorUpsert,
    ConnectorResponse,
    PromoteTicketRequest,
    PromoteTicketResponse,
    TicketStatusUpdate,
    KbQueryResponse,
    CustomerMemberAdd,
    CustomerMemberResponse,
    SupportAccessResponse,
    TicketAnalysisResponse,
    TicketTriageSummary,
    CustomFieldDefUpsert,
    CustomFieldDefResponse,
    TicketCustomFieldsUpdate,
    KbDocumentIngest,
    KbIngestResponse,
    SlackChannelAssign,
    CustomerAckSettings,
    CustomerAckUpdate,
)
from ..models.ticket_analysis import TicketAnalysis
from ..models.support import SupportCustomFieldDef
from ..services.custom_fields import validate_custom_fields, CustomFieldError
from ..services.support_intake import ingest_event
from ..services import connector_config
from ..services import onyx
from ..services import support_access
from ..services import activity_log
from ..services.event_bus import event_bus
from ..services.connectors import slack as slack_connector
from ..services.connectors import gmail as gmail_connector

logger = logging.getLogger(__name__)

connectors_router = APIRouter()
support_router = APIRouter()
# User-scoped (workspace-agnostic) support routes, mounted at /me/support. Powers the
# global nav flyout: every customer the signed-in user can reach, across all workspaces.
me_support_router = APIRouter()


@me_support_router.get("/customers", response_model=list[MeSupportCustomerResponse])
async def my_support_customers(db: Session = Depends(get_db),
                               current_user: User = Depends(get_current_user)):
    """All support customers the current user can reach, flattened across every
    workspace they have support access to. STAFF of a workspace get all its
    customers; CLIENTS get only the account(s) they belong to. Each row carries
    its workspace slug so the caller can link straight to that customer's tickets.

    Used by the top-nav Support flyout, which has no workspace in scope — so this
    mirrors the accessible-workspaces logic from the workspaces list endpoint."""
    # Accessible workspaces: owned, member-of (RBAC), or client-of. Mirrors
    # list_workspaces so the flyout matches the workspace switcher.
    conditions = [Workspace.owner_id == current_user.id]
    member_slugs = get_user_workspace_slugs(current_user.username)
    if member_slugs:
        conditions.append(Workspace.slug.in_(member_slugs))
    client_ws_ids = support_access.workspace_ids_user_is_client_of(db, current_user)
    if client_ws_ids:
        conditions.append(Workspace.id.in_(client_ws_ids))
    workspaces = db.query(Workspace).filter(or_(*conditions)).all()

    out: list[MeSupportCustomerResponse] = []
    for ws in workspaces:
        q = db.query(SupportCustomer).filter(SupportCustomer.workspace_id == ws.id)
        if not support_access.is_workspace_staff(db, current_user, ws):
            # Client-only in this workspace: restrict to their own account(s).
            ids = support_access.client_customer_ids(db, current_user, ws)
            if not ids:
                continue
            q = q.filter(SupportCustomer.id.in_(ids))
        for c in q.order_by(SupportCustomer.name.asc()).all():
            out.append(MeSupportCustomerResponse(
                id=c.id, name=c.name,
                workspace_slug=ws.slug, workspace_name=ws.name,
            ))
    return out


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
                        signing_secret: str | None, customer_id, cfg: dict,
                        customer_resolver=None, signing_secret_resolver=None):
    raw = await request.body()
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="invalid JSON")
    # URL-verification handshake just echoes the challenge (no data is trusted/acted on).
    if payload.get("type") == "url_verification":
        return {"challenge": payload.get("challenge")}
    # Resolve the signing secret (per-workspace apps resolve by team_id), then verify.
    secret = signing_secret
    if secret is None and signing_secret_resolver is not None:
        secret = signing_secret_resolver(payload)
    if not secret:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail="Slack connector not configured")
    if not slack_connector.verify_signature(request.headers, raw, secret):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid Slack signature")
    # App-level endpoint: attribute the message to a client by (team_id, channel_id).
    if customer_id is None and customer_resolver is not None:
        customer_id = customer_resolver(payload)
        if customer_id is None:
            return Response(status_code=200)  # channel not mapped to a client → ignore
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
    """App-level Slack Events endpoint (the single URL configured in the Slack app).

    Verified by the app signing secret; each message is attributed to a client by
    (team_id → workspace install, channel_id → that client's slack connector). Messages
    in unmapped channels are ignored. This is the endpoint for the OAuth-install model."""
    from ..services import slack_install

    def _resolve(payload: dict):
        ev = payload.get("event") or {}
        customer = slack_install.resolve_customer_by_team_channel(
            db, payload.get("team_id"), ev.get("channel"))
        return customer.id if customer else None

    def _resolve_secret(payload: dict):
        return slack_install.signing_secret_for_team(db, payload.get("team_id"))

    return await _handle_slack(request, db, None, None, None, {},
                               customer_resolver=_resolve, signing_secret_resolver=_resolve_secret)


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


@support_router.get("/access", response_model=SupportAccessResponse)
async def support_access_info(slug: str, db: Session = Depends(get_db),
                             current_user: User = Depends(get_current_user_or_api_key)):
    """The caller's support role in this workspace (staff vs client) for the UI."""
    ws = support_access.get_workspace_or_404(db, slug)
    support_access.require_access(db, current_user, ws)
    staff = support_access.is_workspace_staff(db, current_user, ws)
    client_ids = support_access.client_customer_ids(db, current_user, ws)
    return SupportAccessResponse(
        is_staff=staff, is_client=bool(client_ids),
        customer_ids=[str(i) for i in client_ids],
    )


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


@support_router.get("/customers/{customer_id}/acks", response_model=CustomerAckSettings)
async def get_customer_acks(slug: str, customer_id: str, db: Session = Depends(get_db),
                            current_user: User = Depends(get_current_user)):
    """This client's channel-ack settings (staff)."""
    ws = support_access.get_workspace_or_404(db, slug)
    support_access.require_staff(db, current_user, ws)
    c = _customer_in_ws_or_404(db, ws, customer_id)
    return CustomerAckSettings(acks_enabled=c.acks_enabled, ack_templates=c.ack_templates)


@support_router.put("/customers/{customer_id}/acks", response_model=CustomerAckSettings)
async def set_customer_acks(slug: str, customer_id: str, data: CustomerAckUpdate,
                            db: Session = Depends(get_db),
                            current_user: User = Depends(get_current_user)):
    """Toggle acks / set per-template overrides for this client (staff). Templates may
    use {ref} and {summary} placeholders."""
    ws = support_access.get_workspace_or_404(db, slug)
    support_access.require_staff(db, current_user, ws)
    c = _customer_in_ws_or_404(db, ws, customer_id)
    if data.acks_enabled is not None:
        c.acks_enabled = data.acks_enabled
    if data.ack_templates is not None:
        c.ack_templates = data.ack_templates or None
    db.commit()
    db.refresh(c)
    return CustomerAckSettings(acks_enabled=c.acks_enabled, ack_templates=c.ack_templates)


@support_router.put("/customers/{customer_id}/slack-channel", response_model=ConnectorResponse)
async def set_customer_slack_channel(slug: str, customer_id: str, data: SlackChannelAssign,
                                     db: Session = Depends(get_db),
                                     current_user: User = Depends(get_current_user)):
    """Map one Slack channel to this client (OAuth-install model). The bot reads this
    channel → tickets for this customer. Requires the workspace's Slack install; the
    channel must not already be mapped to another client in the workspace (1 channel ↔ 1 client)."""
    ws = support_access.get_workspace_or_404(db, slug)
    support_access.require_staff(db, current_user, ws)
    _customer_in_ws_or_404(db, ws, customer_id)

    from ..services import slack_install
    if slack_install.get_install(db, ws.id) is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="Connect Slack for this workspace first")

    # Enforce one-channel-per-client across the workspace.
    clash = (
        db.query(SupportConnector)
        .join(SupportCustomer, SupportCustomer.id == SupportConnector.customer_id)
        .filter(SupportConnector.channel == "slack",
                SupportConnector.routing_ref == data.channel_id,
                SupportConnector.customer_id != customer_id,
                SupportCustomer.workspace_id == ws.id)
        .first()
    )
    if clash is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="That channel is already mapped to another client")

    connector = (db.query(SupportConnector)
                 .filter(SupportConnector.customer_id == customer_id,
                         SupportConnector.channel == "slack").first())
    if connector is None:
        connector = SupportConnector(customer_id=customer_id, channel="slack",
                                     webhook_token=_secrets.token_urlsafe(24))
        db.add(connector)
    connector.routing_ref = data.channel_id
    connector.enabled = data.enabled
    connector.config = {**(connector.config or {}), "channel_name": data.channel_name}
    connector.status = "connected" if data.enabled else "not_configured"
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


# --- custom field catalog (per customer) + ticket values ---

@support_router.get("/customers/{customer_id}/fields", response_model=list[CustomFieldDefResponse])
async def list_custom_fields(slug: str, customer_id: str, db: Session = Depends(get_db),
                             current_user: User = Depends(get_current_user_or_api_key)):
    """The customer's custom-field catalog (staff, or a client of this account for portal rendering)."""
    ws = support_access.get_workspace_or_404(db, slug)
    _customer_in_ws_or_404(db, ws, customer_id)
    support_access.require_customer_access(db, current_user, ws, customer_id)
    rows = (db.query(SupportCustomFieldDef)
            .filter(SupportCustomFieldDef.customer_id == customer_id)
            .order_by(SupportCustomFieldDef.position.asc()).all())
    return [CustomFieldDefResponse.from_orm(r) for r in rows]


@support_router.put("/customers/{customer_id}/fields", response_model=CustomFieldDefResponse)
async def upsert_custom_field(slug: str, customer_id: str, data: CustomFieldDefUpsert,
                             db: Session = Depends(get_db),
                             current_user: User = Depends(get_current_user)):
    """Define/update a custom field for this customer (staff). Upsert on (customer, key)."""
    ws = support_access.get_workspace_or_404(db, slug)
    support_access.require_staff(db, current_user, ws)
    _customer_in_ws_or_404(db, ws, customer_id)
    if data.field_type == "select" and not data.options:
        raise HTTPException(status_code=422, detail="select fields require options")
    d = (db.query(SupportCustomFieldDef)
         .filter(SupportCustomFieldDef.customer_id == customer_id, SupportCustomFieldDef.key == data.key)
         .first())
    if d is None:
        d = SupportCustomFieldDef(customer_id=customer_id, key=data.key)
        db.add(d)
    d.label = data.label
    d.field_type = data.field_type
    d.options = data.options
    d.required = data.required
    d.position = data.position
    db.commit()
    db.refresh(d)
    return CustomFieldDefResponse.from_orm(d)


@support_router.delete("/customers/{customer_id}/fields/{field_id}",
                       status_code=status.HTTP_204_NO_CONTENT)
async def delete_custom_field(slug: str, customer_id: str, field_id: str,
                             db: Session = Depends(get_db),
                             current_user: User = Depends(get_current_user)):
    ws = support_access.get_workspace_or_404(db, slug)
    support_access.require_staff(db, current_user, ws)
    d = (db.query(SupportCustomFieldDef)
         .filter(SupportCustomFieldDef.id == field_id, SupportCustomFieldDef.customer_id == customer_id)
         .first())
    if d:
        db.delete(d)
        db.commit()


@support_router.patch("/tickets/{ticket_id}/custom-fields", response_model=SupportTicketResponse)
async def set_ticket_custom_fields(slug: str, ticket_id: str, data: TicketCustomFieldsUpdate,
                                   db: Session = Depends(get_db),
                                   current_user: User = Depends(get_current_user)):
    """Set a ticket's custom-field values (staff), validated against the customer's catalog."""
    ws = support_access.get_workspace_or_404(db, slug)
    support_access.require_staff(db, current_user, ws)
    ticket = _ticket_in_ws_or_404(db, ws, ticket_id)
    try:
        cleaned = validate_custom_fields(db, ticket.customer_id, data.custom_fields)
    except CustomFieldError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))
    ticket.custom_fields = {**(ticket.custom_fields or {}), **cleaned}
    db.commit()
    db.refresh(ticket)
    return SupportTicketResponse.from_orm(ticket)


# Triage priority (P0–P3) → issue priority. Carried onto the promoted issue so it
# lands pre-triaged instead of in the backlog with no signal.
_TRIAGE_TO_ISSUE_PRIORITY = {"P0": "critical", "P1": "high", "P2": "normal", "P3": "low"}


def _get_or_create_label(db: Session, repository_id, name: str, color: str) -> Label:
    """Idempotent repo-scoped label by name (Label.name is VARCHAR(50))."""
    name = (name or "").strip()[:50] or "support"
    lbl = (db.query(Label)
           .filter(Label.repository_id == repository_id, Label.name == name).first())
    if not lbl:
        lbl = Label(repository_id=repository_id, name=name, color=color)
        db.add(lbl)
        db.flush()
    return lbl


@support_router.post("/tickets/{ticket_id}/promote", response_model=PromoteTicketResponse)
async def promote_ticket(slug: str, ticket_id: str, data: PromoteTicketRequest,
                         db: Session = Depends(get_db),
                         current_user: User = Depends(get_current_user)):
    """Promote a support ticket into a tracked gpm Issue(type='ticket'). Staff-only;
    the promoter becomes the issue author. Idempotent.

    The ORIGINAL REPORTER is immutable: the customer/reporter attribution is captured
    once in the issue body footer at first promotion and never rewritten. Re-promoting
    is a pure no-op that returns the existing issue — it never touches author, body,
    priority, or labels."""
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

    analysis = (db.query(TicketAnalysis)
                .filter(TicketAnalysis.ticket_id == ticket.id).first())

    title = (ticket.subject or ticket.body_normalized or "Support ticket")[:255]
    # Footer preserves the ORIGINAL REPORTER attribution (immutable) + triage context
    # for whoever picks the issue up.
    footer = [
        f"_Promoted from {ticket.channel} support ticket "
        f"(reporter: {ticket.reporter_display or ticket.reporter_external_id or 'unknown'})._"
    ]
    if analysis:
        bits = [b for b in (
            f"priority {analysis.priority}" if analysis.priority else None,
            f"category {analysis.category}" if analysis.category else None,
            f"route {analysis.routing_destination}" if analysis.routing_destination else None,
        ) if b]
        if bits:
            footer.append(f"_Triage: {', '.join(bits)}._")
    body = f"{ticket.body_normalized}\n\n---\n" + "\n".join(footer)

    issue = Issue(
        repository_id=repository.id, number=next_number, title=title, body=body,
        type="ticket", author_id=current_user.id, created_via="human",
    )
    # Carry triage priority onto the issue so it isn't dumped into the backlog unranked.
    if analysis and analysis.priority in _TRIAGE_TO_ISSUE_PRIORITY:
        issue.priority = IssuePriority(_TRIAGE_TO_ISSUE_PRIORITY[analysis.priority])
    db.add(issue)
    db.flush()

    # Tag the issue so it's findable as support-originated + by customer account.
    labels = [_get_or_create_label(db, repository.id, "support", LabelColor.BLUE.value)]
    if ticket.customer and ticket.customer.name:
        labels.append(_get_or_create_label(db, repository.id, ticket.customer.name,
                                            LabelColor.VIOLET.value))
    issue.labels = labels

    # Audit-trail parity with the normal create path (durable issue_events history).
    activity_log.record_event(
        db, "created", issue=issue, repository_id=repository.id,
        actor=current_user.username, actor_id=current_user.id,
    )

    ticket.promoted_issue_id = issue.id
    db.commit()
    db.refresh(issue)

    # Fire the same automation events as issues.create_issue so promoted issues flow
    # through routing/auto-label/notification rules instead of landing silently. This
    # runs only on FIRST promotion — the idempotent branch above returns before here.
    await event_bus.emit("issue_created", {
        "issue": {
            "id": str(issue.id),
            "title": issue.title,
            "number": issue.number,
            "state": str(issue.state.value) if issue.state else "open",
            "priority": str(issue.priority.value) if issue.priority else "normal",
        },
        "actor": {"id": str(current_user.id), "username": current_user.username},
        "repository": {"id": str(repository.id), "name": repository.name},
    })
    if issue.labels:
        await event_bus.emit("issue_labeled", {
            "issue": {"id": str(issue.id), "title": issue.title, "number": issue.number},
            "labels": [{"id": str(l.id), "name": l.name} for l in issue.labels],
            "actor": {"id": str(current_user.id), "username": current_user.username},
            "repository": {"id": str(repository.id), "name": repository.name},
        })

    return PromoteTicketResponse(ticket_id=ticket.id, issue_id=issue.id,
                                 issue_number=issue.number, repo=data.repo)


@support_router.get("/tickets/{ticket_id}/analysis", response_model=TicketAnalysisResponse)
async def get_ticket_analysis(slug: str, ticket_id: str, db: Session = Depends(get_db),
                              current_user: User = Depends(get_current_user_or_api_key)):
    """The triage verdict (category/priority/route/known-issue) for a ticket. Staff,
    or a client who owns the ticket's account."""
    ws = support_access.get_workspace_or_404(db, slug)
    ticket = _ticket_in_ws_or_404(db, ws, ticket_id)
    support_access.require_customer_access(db, current_user, ws, ticket.customer_id)
    analysis = db.query(TicketAnalysis).filter(TicketAnalysis.ticket_id == ticket_id).first()
    if not analysis:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not analyzed yet")
    return TicketAnalysisResponse.from_orm(analysis)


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


@support_router.post("/customers/{customer_id}/kb/documents", response_model=KbIngestResponse,
                     status_code=status.HTTP_201_CREATED)
async def kb_ingest_document(slug: str, customer_id: str, data: KbDocumentIngest,
                            db: Session = Depends(get_db),
                            current_user: User = Depends(get_current_user)):
    """Ingest a KB document (help article / runbook) into the customer's KnowledgeHub
    (Onyx) document set. Staff-only. Idempotent on ``doc_id`` (upsert in Onyx)."""
    ws = support_access.get_workspace_or_404(db, slug)
    support_access.require_staff(db, current_user, ws)
    _customer_in_ws_or_404(db, ws, customer_id)
    if not onyx.is_enabled():
        return KbIngestResponse(enabled=False)
    doc_id = data.doc_id or f"kb-{customer_id}-{_secrets.token_hex(8)}"
    ok = onyx.ingest_document(
        customer_id, doc_id=doc_id, title=data.title, text=data.text, url=data.url,
        extra_metadata={"kind": "kb_article", "ingested_by": current_user.username},
    )
    return KbIngestResponse(enabled=True, ingested=ok, doc_id=doc_id)


@support_router.post("/tickets/{ticket_id}/ingest", response_model=KbIngestResponse,
                     status_code=status.HTTP_202_ACCEPTED)
async def ingest_ticket_to_kb(slug: str, ticket_id: str, db: Session = Depends(get_db),
                             current_user: User = Depends(get_current_user)):
    """Manually push a ticket into its customer's KnowledgeHub (Onyx), independent of
    status. Staff-only. Enqueues the same task the resolve flow uses."""
    ws = support_access.get_workspace_or_404(db, slug)
    support_access.require_staff(db, current_user, ws)
    ticket = _ticket_in_ws_or_404(db, ws, ticket_id)
    if not onyx.is_enabled():
        return KbIngestResponse(enabled=False)
    try:
        from ..tasks.support_tasks import onyx_ingest_ticket
        onyx_ingest_ticket.delay(str(ticket.id))
    except Exception:
        logger.warning("could not enqueue onyx ingest for ticket %s", ticket.id, exc_info=True)
    return KbIngestResponse(enabled=True, ingested=True, doc_id=f"ticket-{ticket.id}")


@support_router.post("/tickets", response_model=SupportTicketResponse,
                     status_code=status.HTTP_201_CREATED)
async def create_ticket(slug: str, data: SupportTicketCreate, db: Session = Depends(get_db),
                        current_user: User = Depends(get_current_user)):
    """Manually log a support ticket (channel='manual') — the non-connector intake path.

    Staff may log a ticket for any customer in the workspace (e.g. a phone/walk-in report);
    a client may submit for an account they belong to (the customer is inferred when they
    belong to exactly one). The (channel, source_message_id) idempotency guard is satisfied
    with a fresh ``manual:<uuid>`` id, so manual creates never collide."""
    ws = support_access.get_workspace_or_404(db, slug)
    support_access.require_access(db, current_user, ws)
    is_staff = support_access.is_workspace_staff(db, current_user, ws)

    # Resolve which customer the ticket is attributed to. A single-account client needn't
    # specify it; staff (and multi-account clients) must.
    customer_id = data.customer_id
    if customer_id is None and not is_staff:
        client_ids = support_access.client_customer_ids(db, current_user, ws)
        if len(client_ids) == 1:
            customer_id = client_ids[0]
    if customer_id is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="customer_id is required.")
    # Customer must live in this workspace, and the caller must be allowed to file for it
    # (staff, or a client of exactly this account — else 403/404).
    _customer_in_ws_or_404(db, ws, customer_id)
    support_access.require_customer_access(db, current_user, ws, customer_id)

    # Validate any custom-field values against the customer's catalog (same path as the
    # staff custom-fields editor).
    cleaned = None
    if data.custom_fields:
        try:
            cleaned = validate_custom_fields(db, customer_id, data.custom_fields)
        except CustomFieldError as e:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))

    ticket = SupportTicket(
        customer_id=customer_id,
        channel="manual",
        source_message_id=f"manual:{uuid.uuid4()}",
        # A client is the reporter; a staff-logged ticket records the acting staff as author
        # in raw_meta but leaves reporter_display for whoever they're logging on behalf of.
        reporter_external_id=(None if is_staff else current_user.email),
        reporter_display=(data.reporter_display or current_user.username),
        subject=data.subject,
        body_normalized=data.body,
        raw_meta={"source": "manual", "created_by": current_user.username,
                  "created_by_staff": is_staff},
        custom_fields=cleaned,
        status="open",
        classification="issue",
    )
    db.add(ticket)
    db.commit()
    db.refresh(ticket)
    return SupportTicketResponse.from_orm(ticket)


@support_router.get("/tickets", response_model=list[SupportTicketResponse])
async def list_support_tickets(
    slug: str,
    customer_id: str | None = Query(None),
    channel: str | None = Query(None, pattern="^(slack|gmail|teams|manual)$"),
    status_filter: str | None = Query(None, alias="status"),
    cf: str | None = Query(None, description="JSON object of custom-field equality filters"),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Tickets in this workspace (newest first). Staff see all; a client sees only the
    tickets of the account(s) they belong to (the portal). ``cf`` filters by custom
    fields, e.g. cf={"region":"EU"} → custom_fields @> that object."""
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
    if cf:
        try:
            cf_obj = json.loads(cf)
            if not isinstance(cf_obj, dict):
                raise ValueError
        except ValueError:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="cf must be a JSON object")
        q = q.filter(SupportTicket.custom_fields.contains(cf_obj))  # JSONB @>
    rows = q.order_by(SupportTicket.created_at.desc()).limit(limit).all()

    # Attach the compact triage verdict (category/priority/route + known-issue) so the
    # UI can badge tickets without an N+1 fetch of /analysis per row.
    analyses = {}
    if rows:
        for a in (db.query(TicketAnalysis)
                  .filter(TicketAnalysis.ticket_id.in_([r.id for r in rows])).all()):
            analyses[a.ticket_id] = a

    # Batch-resolve promoted issues → (owner, repo, number) so the "Promoted" badge
    # can deep-link even after a reload, without an N+1 per row.
    promoted = {}
    promoted_ids = [r.promoted_issue_id for r in rows if r.promoted_issue_id]
    if promoted_ids:
        for iid, num, rname, uname in (
            db.query(Issue.id, Issue.number, Repository.name, User.username)
            .join(Repository, Repository.id == Issue.repository_id)
            .join(User, User.id == Repository.owner_id)
            .filter(Issue.id.in_(promoted_ids)).all()
        ):
            promoted[iid] = (uname, rname, num)

    out = []
    for r in rows:
        resp = SupportTicketResponse.from_orm(r)
        a = analyses.get(r.id)
        if a is not None:
            resp.triage = TicketTriageSummary(
                category=a.category, priority=a.priority,
                routing_destination=a.routing_destination,
                has_known_issue=a.known_issue_ticket_id is not None,
            )
        p = promoted.get(r.promoted_issue_id) if r.promoted_issue_id else None
        if p:
            resp.promoted_issue_owner, resp.promoted_issue_repo, resp.promoted_issue_number = p
        out.append(resp)
    return out
