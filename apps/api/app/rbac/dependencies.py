"""FastAPI dependencies for RBAC permission checks."""

from fastapi import Depends, HTTPException, status
from sqlalchemy.orm import Session
from ..core.database import get_db
from ..middleware.auth import get_current_user
from ..models.user import User
from .enforcer import check_permission


class RequirePermission:
    """FastAPI dependency that checks Casbin permissions.

    Usage:
        @router.post("", dependencies=[Depends(RequirePermission("issues", "create"))])
        async def create_issue(...):
    """

    def __init__(self, resource: str, action: str):
        self.resource = resource
        self.action = action

    def __call__(
        self,
        current_user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> User:
        workspace_slug = "acme-engineering"

        if check_permission(current_user.username, workspace_slug, self.resource, self.action):
            return current_user

        # Fallback: owner always has access
        from ..models.workspace import Workspace
        workspace = db.query(Workspace).filter(Workspace.slug == workspace_slug).first()
        if workspace and workspace.owner_id == current_user.id:
            return current_user

        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Permission denied: requires {self.action} on {self.resource}",
        )