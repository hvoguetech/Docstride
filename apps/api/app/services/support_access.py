"""Workspace-scoped, two-audience access control for the support product.

Support lives under a workspace (/workspaces/{slug}/support). Within a workspace a
user is either:
  * STAFF  — a member/owner of that workspace → sees ALL its customers/tickets and
             may run staff actions (connectors, promote, status, members).
  * CLIENT — linked (support_customer_members) to a customer whose workspace is this
             one → sees ONLY their own account's tickets (the portal), no staff actions.

A user can be staff of their own (domain) workspace AND a client of another — the
role is always evaluated relative to the workspace in hand.
"""

from __future__ import annotations

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from ..models.workspace import Workspace
from ..models.support import SupportCustomer, SupportCustomerMember
from ..rbac.enforcer import get_user_roles


def get_workspace_or_404(db: Session, slug: str) -> Workspace:
    ws = db.query(Workspace).filter(Workspace.slug == slug).first()
    if not ws:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    return ws


def is_workspace_staff(db: Session, user, workspace: Workspace) -> bool:
    """Member/owner of the workspace = staff (the centralized support console)."""
    if workspace.owner_id == user.id:
        return True
    try:
        return bool(get_user_roles(user.username, workspace.slug))
    except Exception:
        return False


def client_customer_ids(db: Session, user, workspace: Workspace) -> list:
    """Customer account ids in THIS workspace the user is a client of ([] ⇒ not a client)."""
    rows = (
        db.query(SupportCustomerMember.customer_id)
        .join(SupportCustomer, SupportCustomer.id == SupportCustomerMember.customer_id)
        .filter(
            SupportCustomerMember.user_id == user.id,
            SupportCustomer.workspace_id == workspace.id,
        )
        .all()
    )
    return [r[0] for r in rows]


def require_staff(db: Session, user, workspace: Workspace) -> None:
    if not is_workspace_staff(db, user, workspace):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Staff-only action for this workspace's support.")


def require_access(db: Session, user, workspace: Workspace) -> None:
    """Any support access to the workspace: staff, or a client of one of its accounts."""
    if is_workspace_staff(db, user, workspace) or client_customer_ids(db, user, workspace):
        return
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                        detail="You don't have support access to this workspace.")


def require_customer_access(db: Session, user, workspace: Workspace, customer_id) -> None:
    """Staff of the workspace, or a client who belongs to this specific customer."""
    if is_workspace_staff(db, user, workspace):
        return
    if str(customer_id) in {str(i) for i in client_customer_ids(db, user, workspace)}:
        return
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                        detail="You don't have access to this customer account.")


def workspace_ids_user_is_client_of(db: Session, user) -> list:
    """Distinct workspace ids where the user is a support client (for the switcher)."""
    rows = (
        db.query(SupportCustomer.workspace_id)
        .join(SupportCustomerMember, SupportCustomerMember.customer_id == SupportCustomer.id)
        .filter(SupportCustomerMember.user_id == user.id,
                SupportCustomer.workspace_id.isnot(None))
        .distinct()
        .all()
    )
    return [r[0] for r in rows]
