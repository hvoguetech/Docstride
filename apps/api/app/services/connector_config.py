"""Resolve + read per-customer connector configuration (Settings-UI driven)."""

from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from ..core.crypto import decrypt_secret
from ..models.support import SupportConnector


def resolve_by_token(db: Session, channel: str, webhook_token: str) -> Optional[SupportConnector]:
    """Find the connector an inbound webhook URL token belongs to (channel-checked)."""
    if not webhook_token:
        return None
    return (
        db.query(SupportConnector)
        .filter(
            SupportConnector.webhook_token == webhook_token,
            SupportConnector.channel == channel,
        )
        .first()
    )


def signing_secret(connector: SupportConnector) -> Optional[str]:
    return decrypt_secret(connector.signing_secret_enc)


def bot_token(connector: SupportConnector) -> Optional[str]:
    return decrypt_secret(connector.bot_token_enc)


def classifier_cfg(connector: SupportConnector) -> dict:
    """Extract the classifier overrides stored on the connector (empty → env defaults)."""
    cfg = connector.config or {}
    out: dict = {}
    if cfg.get("keywords") is not None:
        out["keywords"] = [str(k).strip().lower() for k in cfg["keywords"] if str(k).strip()]
    if cfg.get("trigger"):
        out["trigger"] = cfg["trigger"]
    if cfg.get("support_channels"):
        out["support_channels"] = [str(c).strip() for c in cfg["support_channels"]]
    return out
