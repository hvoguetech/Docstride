"""Outbound email (best-effort) via SMTP — provider-agnostic: SES / Postmark / Resend / Mailgun /
Gmail all speak SMTP, so a single code path works for whatever the workspace configures in Railway.

Fail-open: if SMTP isn't configured (no SMTP_HOST / EMAIL_FROM), ``send_email`` is a no-op returning
False, so callers (e.g. invitations) still work via their fallback (the copyable invite link). SMTP
is blocking, so use ``send_email_background`` off the request path — mirrors the Slack-DM pattern.
"""

from __future__ import annotations

import logging
import os
import re
import smtplib
import ssl
import threading
from email.message import EmailMessage
from html import escape
from typing import Optional

from ..core.config import settings

logger = logging.getLogger(__name__)


def email_enabled() -> bool:
    """True when SMTP is configured enough to send (host + from address)."""
    return bool(settings.SMTP_HOST and settings.EMAIL_FROM)


def _html_to_text(html: str) -> str:
    """Crude HTML→text for the plain-text alternative part (links kept inline elsewhere)."""
    text = re.sub(r"(?is)<br\s*/?>", "\n", html)
    text = re.sub(r"(?is)</p>", "\n\n", text)
    text = re.sub(r"(?s)<[^>]+>", "", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def send_email(to: str, subject: str, html: str, text: Optional[str] = None) -> bool:
    """Send one email synchronously (blocking). Returns True on success, False if disabled/failed.
    Never raises — delivery is best-effort."""
    if not email_enabled() or not to:
        return False
    try:
        msg = EmailMessage()
        msg["From"] = f"{settings.EMAIL_FROM_NAME or 'Revora'} <{settings.EMAIL_FROM}>"
        msg["To"] = to
        msg["Subject"] = subject
        msg.set_content(text or _html_to_text(html))
        msg.add_alternative(html, subtype="html")

        port = settings.SMTP_PORT or 587
        if port == 465:  # implicit TLS
            with smtplib.SMTP_SSL(settings.SMTP_HOST, port, timeout=15,
                                  context=ssl.create_default_context()) as s:
                _auth_and_send(s, msg)
        else:            # plain + STARTTLS (587/25)
            with smtplib.SMTP(settings.SMTP_HOST, port, timeout=15) as s:
                if settings.SMTP_STARTTLS:
                    s.starttls(context=ssl.create_default_context())
                _auth_and_send(s, msg)
        return True
    except Exception:  # pragma: no cover - delivery is best-effort
        logger.warning("email send to %s failed", to, exc_info=True)
        return False


def _auth_and_send(server: smtplib.SMTP, msg: EmailMessage) -> None:
    if settings.SMTP_USERNAME:
        server.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD or "")
    server.send_message(msg)


def send_email_background(to: str, subject: str, html: str, text: Optional[str] = None) -> None:
    """Fire-and-forget send off the request path (SMTP is blocking). No-op when disabled or under
    pytest (a background thread fights the transactional test harness)."""
    if not email_enabled() or os.environ.get("PYTEST_CURRENT_TEST"):
        return
    try:
        threading.Thread(target=send_email, args=(to, subject, html, text), daemon=True).start()
    except Exception:  # pragma: no cover - scheduling is best-effort
        logger.debug("could not schedule email to %s", to, exc_info=True)


def invitation_html(workspace_name: str, inviter: Optional[str], role: str, invite_url: str) -> str:
    """The invite email body — one clear call-to-action to the /invite/{token} accept page."""
    who = f"@{escape(inviter)}" if inviter else "Someone"
    ws = escape(workspace_name or "a workspace")
    role_s = escape(role or "member")
    return f"""\
<div style="font-family:-apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif;max-width:520px;margin:0 auto;color:#111">
  <h2 style="font-size:18px;margin:0 0 12px">You're invited to join {ws}</h2>
  <p style="font-size:14px;line-height:1.5;color:#333">
    {who} invited you to join <strong>{ws}</strong> as <strong>{role_s}</strong> on Revora.
  </p>
  <p style="margin:20px 0">
    <a href="{escape(invite_url)}"
       style="background:#111;color:#fff;text-decoration:none;padding:10px 18px;border-radius:8px;font-size:14px;display:inline-block">
      Accept invitation
    </a>
  </p>
  <p style="font-size:12px;color:#666;line-height:1.5">
    Or paste this link into your browser:<br>
    <a href="{escape(invite_url)}" style="color:#555">{escape(invite_url)}</a><br>
    This invite expires in 14 days. If you weren't expecting it, you can ignore this email.
  </p>
</div>"""
