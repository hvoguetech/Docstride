"""Workspace Slack install: OAuth state signing, install lookup, event routing.

One platform Slack app; each workspace owner installs it (one WorkspaceSlackInstall
per workspace/team). Inbound events arrive at a single app-level endpoint and are
routed: team_id → install → workspace, then channel_id → SupportConnector → customer.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import time
from typing import Optional

from sqlalchemy.orm import Session

from ..core.config import settings
from ..core.crypto import decrypt_secret
from ..models.support import SupportConnector, SupportCustomer, WorkspaceSlackInstall

logger = logging.getLogger(__name__)

_STATE_MAX_AGE = 600   # 10 min


def sign_state(workspace_id) -> str:
    """A tamper-proof OAuth ``state`` carrying the workspace id (CSRF + binding)."""
    payload = f"{workspace_id}:{int(time.time())}"
    sig = hmac.new(settings.SECRET_KEY.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return base64.urlsafe_b64encode(f"{payload}:{sig}".encode()).decode()


def verify_state(token: str) -> Optional[str]:
    """Return the workspace id if ``token`` is a valid, unexpired state, else None."""
    try:
        raw = base64.urlsafe_b64decode(token.encode()).decode()
        workspace_id, ts, sig = raw.rsplit(":", 2)
    except (ValueError, TypeError):
        return None
    expected = hmac.new(settings.SECRET_KEY.encode(), f"{workspace_id}:{ts}".encode(),
                        hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, sig):
        return None
    try:
        if int(time.time()) - int(ts) > _STATE_MAX_AGE:
            return None
    except ValueError:
        return None
    return workspace_id


def get_install(db: Session, workspace_id) -> Optional[WorkspaceSlackInstall]:
    return (db.query(WorkspaceSlackInstall)
            .filter(WorkspaceSlackInstall.workspace_id == workspace_id).first())


def resolve_install_by_team(db: Session, team_id: str) -> Optional[WorkspaceSlackInstall]:
    if not team_id:
        return None
    return (db.query(WorkspaceSlackInstall)
            .filter(WorkspaceSlackInstall.team_id == team_id).first())


def bot_token(install: WorkspaceSlackInstall) -> Optional[str]:
    return decrypt_secret(install.bot_token_enc) if install and install.bot_token_enc else None


def resolve_customer_by_team_channel(db: Session, team_id: str, channel_id: str
                                     ) -> Optional[SupportCustomer]:
    """The client a Slack message belongs to: team → workspace, channel → connector.

    Returns the SupportCustomer whose enabled slack connector maps this channel, or
    None (message ignored) when the channel isn't bound to any client."""
    install = resolve_install_by_team(db, team_id)
    if install is None or not channel_id:
        return None
    connector = (
        db.query(SupportConnector)
        .join(SupportCustomer, SupportCustomer.id == SupportConnector.customer_id)
        .filter(
            SupportConnector.channel == "slack",
            SupportConnector.routing_ref == channel_id,
            SupportConnector.enabled.is_(True),
            SupportCustomer.workspace_id == install.workspace_id,
        )
        .first()
    )
    if connector is None:
        return None
    return db.query(SupportCustomer).filter(SupportCustomer.id == connector.customer_id).first()
