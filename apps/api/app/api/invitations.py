"""Workspace invitation API — invite-by-email (spec 797e1cdd, atlas #271).

Owner/admin create/list/revoke email invitations to a workspace; a tokened link lets the
invitee accept (see the accept endpoint, atlas #274). Reuses the members/RBAC plumbing —
an accepted invite grants the same team role (+ optional per-project access).

Only a HASH of the invite token is stored (models/invitation.py); the raw token lives
only in the returned/emailed link.
"""

import hashlib
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..core.config import settings
from ..core.database import get_db
from ..middleware.auth import get_current_user
from ..models.user import User
from ..models.invitation import Invitation
from ..rbac.enforcer import get_workspace_members
from .members import (
    get_workspace_or_404,
    _require_member_admin,
    _validate_role,
    DEFAULT_ROLE,
)

router = APIRouter()

INVITE_TTL_DAYS = 14
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _invite_url(token: str) -> str:
    return f"{settings.FRONTEND_BASE_URL.rstrip('/')}/invite/{token}"


class CreateInvitationRequest(BaseModel):
    email: str
    role: str = DEFAULT_ROLE
    project_repo_ids: Optional[List[str]] = None


class InvitationResponse(BaseModel):
    id: str
    email: str
    role: str
    status: str
    project_repo_ids: Optional[List[str]] = None
    invited_by: Optional[str] = None
    created_at: Optional[str] = None
    expires_at: Optional[str] = None
    accepted_at: Optional[str] = None
    # Present ONLY on create — the raw link is shown once so the admin can copy/share it.
    invite_url: Optional[str] = None


def _to_response(inv: Invitation, db: Session, *, invite_url: Optional[str] = None) -> InvitationResponse:
    inviter = None
    if inv.invited_by_id:
        u = db.query(User).filter(User.id == inv.invited_by_id).first()
        inviter = u.username if u else None
    return InvitationResponse(
        id=str(inv.id),
        email=inv.email,
        role=inv.role,
        status=inv.status,
        project_repo_ids=inv.project_repo_ids,
        invited_by=inviter,
        created_at=str(inv.created_at) if inv.created_at else None,
        expires_at=str(inv.expires_at) if inv.expires_at else None,
        accepted_at=str(inv.accepted_at) if inv.accepted_at else None,
        invite_url=invite_url,
    )


def _member_emails(slug: str, db: Session) -> set:
    """Lower-cased emails of the workspace's current members."""
    emails = set()
    for m in get_workspace_members(slug):
        u = db.query(User).filter(User.username == m["username"]).first()
        if u and u.email:
            emails.add(u.email.lower())
    return emails


@router.post("", response_model=InvitationResponse)
async def create_invitation(
    slug: str,
    data: CreateInvitationRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create an email invitation to this workspace (owner/admin only). Returns the
    invitation with a one-time invite link."""
    ws = get_workspace_or_404(slug, db)
    _require_member_admin(ws, current_user)
    _validate_role(data.role)

    email = (data.email or "").strip().lower()
    if not _EMAIL_RE.match(email):
        raise HTTPException(400, "A valid email address is required")

    if email in _member_emails(slug, db):
        raise HTTPException(400, "That email already belongs to a workspace member")

    # One pending invite per (workspace, email): re-issuing supersedes the old pending
    # token (also keeps the partial unique index happy).
    existing = (
        db.query(Invitation)
        .filter(
            Invitation.workspace_id == ws.id,
            Invitation.email == email,
            Invitation.status == "pending",
        )
        .first()
    )
    if existing:
        existing.status = "revoked"
        db.flush()

    token = secrets.token_urlsafe(32)
    inv = Invitation(
        workspace_id=ws.id,
        email=email,
        role=data.role,
        project_repo_ids=data.project_repo_ids or None,
        token_hash=_hash_token(token),
        status="pending",
        invited_by_id=current_user.id,
        expires_at=datetime.now(timezone.utc) + timedelta(days=INVITE_TTL_DAYS),
    )
    db.add(inv)
    db.commit()
    db.refresh(inv)

    # Email delivery is atlas #275; for now the create response carries the link so the
    # UI can show/copy it.
    return _to_response(inv, db, invite_url=_invite_url(token))


@router.get("", response_model=List[InvitationResponse])
async def list_invitations(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List this workspace's invitations, newest first (owner/admin only). No tokens."""
    ws = get_workspace_or_404(slug, db)
    _require_member_admin(ws, current_user)
    invs = (
        db.query(Invitation)
        .filter(Invitation.workspace_id == ws.id)
        .order_by(Invitation.created_at.desc())
        .limit(100)
        .all()
    )
    return [_to_response(i, db) for i in invs]


@router.delete("/{invitation_id}")
async def revoke_invitation(
    slug: str,
    invitation_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Revoke a pending invitation (owner/admin only). Idempotent."""
    ws = get_workspace_or_404(slug, db)
    _require_member_admin(ws, current_user)
    try:
        inv = (
            db.query(Invitation)
            .filter(Invitation.id == invitation_id, Invitation.workspace_id == ws.id)
            .first()
        )
    except Exception:
        inv = None  # malformed UUID → not found
    if not inv:
        raise HTTPException(404, "Invitation not found")
    if inv.status == "pending":
        inv.status = "revoked"
        db.commit()
    return {"status": "revoked", "id": str(inv.id)}
