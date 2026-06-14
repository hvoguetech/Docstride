"""Shared repository access control.

Allows the repo owner OR a member of the repo's workspace (casbin roles keyed by
workspace slug). Replaces the previous owner-only checks so non-owner collaborators
can read/write repos in workspaces they belong to.
"""

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from ..models.workspace import Workspace
from ..rbac.enforcer import get_user_roles


def ensure_repo_access(repository, current_user, db: Session) -> None:
    """Raise 403 unless the user owns the repo or is a member of its workspace."""
    if repository is not None and repository.owner_id == current_user.id:
        return
    workspace_id = getattr(repository, "workspace_id", None)
    if workspace_id:
        ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
        if ws is not None:
            try:
                if get_user_roles(current_user.username, ws.slug):
                    return
            except Exception:
                pass
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
