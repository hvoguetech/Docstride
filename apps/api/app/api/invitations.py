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
from ..core.access import CONFINED_ROLES
from ..middleware.auth import get_current_user
from ..models.user import User
from ..models.invitation import Invitation
from ..models.workspace import Workspace
from ..models.repository import Repository, RepositoryMember
from ..rbac.enforcer import get_workspace_members, get_user_roles, assign_role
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
    # Present ONLY on create — True when an invite email was dispatched (SMTP configured).
    emailed: Optional[bool] = None


def _to_response(inv: Invitation, db: Session, *, invite_url: Optional[str] = None,
                 emailed: Optional[bool] = None) -> InvitationResponse:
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
        emailed=emailed,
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

    # Best-effort invite email (atlas #275). No-op when SMTP is unconfigured, so the copyable link
    # in the response stays the reliable fallback either way.
    url = _invite_url(token)
    from ..services import email as email_svc
    ws_name = getattr(ws, "name", None) or slug
    email_svc.send_email_background(
        email,
        f"You're invited to join {ws_name}",
        email_svc.invitation_html(ws_name, current_user.username, data.role, url),
    )
    return _to_response(inv, db, invite_url=url, emailed=email_svc.email_enabled())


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


# ── Token-scoped accept (atlas #274) ──────────────────────────────────────────────────────────────
# The invitee lands on /invite/{token} without knowing the workspace slug — the token resolves it.
# Mounted at {API_V1_STR}/invitations (NOT under /workspaces/{slug}). Accepting grants the invited
# role via the normal RBAC path (membership ⇒ project access), plus any per-project scope for a
# confined ``customer``.

accept_router = APIRouter()


def _lookup_invite(token: str, db: Session) -> Optional[Invitation]:
    if not token:
        return None
    return db.query(Invitation).filter(Invitation.token_hash == _hash_token(token)).first()


def _is_expired(inv: Invitation) -> bool:
    exp = inv.expires_at
    if exp is None:
        return False
    if exp.tzinfo is None:                    # stored naive → treat as UTC
        exp = exp.replace(tzinfo=timezone.utc)
    return exp < datetime.now(timezone.utc)


class InvitePreview(BaseModel):
    workspace_slug: str
    workspace_name: Optional[str] = None
    role: str
    email: str
    invited_by: Optional[str] = None
    status: str            # pending | expired | accepted | revoked
    valid: bool            # true only when it can still be accepted
    email_matches: Optional[bool] = None   # does the signed-in user's email match the invite?


@accept_router.get("/{token}", response_model=InvitePreview)
async def preview_invitation(
    token: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Preview an invite from its token so the /invite/{token} page can show what you're joining
    (and whether you're signed in with the invited email) before you accept."""
    inv = _lookup_invite(token, db)
    if not inv:
        raise HTTPException(404, "Invitation not found")
    ws = db.query(Workspace).filter(Workspace.id == inv.workspace_id).first()
    status_val = inv.status
    if status_val == "pending" and _is_expired(inv):
        status_val = "expired"
    return InvitePreview(
        workspace_slug=ws.slug if ws else "",
        workspace_name=getattr(ws, "name", None) if ws else None,
        role=inv.role,
        email=inv.email,
        invited_by=(inv.invited_by.username if inv.invited_by else None),
        status=status_val,
        valid=(status_val == "pending" and ws is not None),
        email_matches=((current_user.email or "").strip().lower() == inv.email.lower()),
    )


@accept_router.post("/{token}/accept")
async def accept_invitation(
    token: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Redeem an invite: add the signed-in user to the workspace with the invited role (+ any
    per-project scope for a confined customer). Requires signing in with the invited email."""
    inv = _lookup_invite(token, db)
    if not inv:
        raise HTTPException(404, "Invitation not found")
    ws = db.query(Workspace).filter(Workspace.id == inv.workspace_id).first()
    if not ws:
        raise HTTPException(404, "That workspace no longer exists")
    if inv.status == "revoked":
        raise HTTPException(409, "This invitation was revoked")
    if inv.status == "accepted":
        # Idempotent for the same user; otherwise the token was already used.
        if inv.accepted_user_id == current_user.id:
            return {"status": "accepted", "workspace_slug": ws.slug, "role": inv.role, "granted_projects": []}
        raise HTTPException(409, "This invitation has already been accepted")
    if _is_expired(inv):
        inv.status = "expired"
        db.commit()
        raise HTTPException(410, "This invitation has expired — ask for a new one")
    # Invites target a specific email; the accepting account must match it.
    if (current_user.email or "").strip().lower() != inv.email.lower():
        raise HTTPException(
            403, f"This invite was sent to {inv.email}. Sign in with that address to accept it.")

    # Grant the workspace role (only if they aren't already a member — don't clobber an existing role).
    if not (get_user_roles(current_user.username, ws.slug) or []):
        assign_role(current_user.username, inv.role, ws.slug)

    # Per-project scope applies only to a confined role (customer); members reach all projects anyway.
    granted: list[str] = []
    if inv.role in CONFINED_ROLES and inv.project_repo_ids:
        for rid in inv.project_repo_ids:
            repo = (
                db.query(Repository)
                .filter(Repository.id == rid, Repository.workspace_id == ws.id)
                .first()
            )
            if not repo:
                continue
            exists = (
                db.query(RepositoryMember)
                .filter(RepositoryMember.repository_id == repo.id, RepositoryMember.user_id == current_user.id)
                .first()
            )
            if not exists:
                db.add(RepositoryMember(repository_id=repo.id, user_id=current_user.id,
                                        granted_by=inv.invited_by_id))
                granted.append(str(repo.id))

    inv.status = "accepted"
    inv.accepted_at = datetime.now(timezone.utc)
    inv.accepted_user_id = current_user.id
    db.commit()

    for rid in granted:  # mirror per-project grants into FGA (no-op while off)
        try:
            from ..rbac import fga
            fga.grant_repo_member(current_user.username, rid)
        except Exception:
            pass

    return {"status": "accepted", "workspace_slug": ws.slug, "role": inv.role, "granted_projects": granted}
