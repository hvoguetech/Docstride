"""Default 'Drafts' folder for Builder-created specs.

Specs born in the Builder (`/spec`, project-less generate) are workspace-level, so without a home
they land at the Documents root and get lost in a flat pile. Filing them into a per-workspace
**Drafts** folder on creation keeps them organized and findable. Reuses the existing Folder model —
no schema change. Best-effort: never raises into the spec-creation path.
"""

from __future__ import annotations

import re
import uuid
from typing import Optional

from sqlalchemy.orm import Session

from ..models.document import Folder

DRAFTS_FOLDER_NAME = "Drafts"


def _ltree_label(name: str, folder_id) -> str:
    """ltree-safe, unique folder label (mirrors api.folders.folder_ltree_label)."""
    safe = re.sub(r"[^A-Za-z0-9_]", "_", name or "") or "folder"
    return f"{safe[:200]}_{str(folder_id).replace('-', '')}"


def ensure_drafts_folder(db: Session, workspace_id, *, slug: Optional[str] = None) -> Optional[Folder]:
    """Return the workspace's root 'Drafts' folder, creating it on first use. Returns None when there
    is no workspace (repo-only contexts don't file into it) or on any error — the caller then leaves
    the spec folder-less rather than failing to create it."""
    if workspace_id is None:
        return None
    try:
        folder = (db.query(Folder)
                  .filter(Folder.workspace_id == workspace_id,
                          Folder.parent_id.is_(None),
                          Folder.name == DRAFTS_FOLDER_NAME).first())
        if folder is not None:
            return folder

        new_id = uuid.uuid4()  # id first so the leaf label can embed it (uniqueness)
        folder = Folder(
            id=new_id, workspace_id=workspace_id, repository_id=None, parent_id=None,
            name=DRAFTS_FOLDER_NAME, path=_ltree_label(DRAFTS_FOLDER_NAME, new_id),
        )
        db.add(folder)
        db.flush()

        # FGA folder.workspace home edge (best-effort; no-op while FGA is off) — mirrors the folder
        # create endpoint so the folder is visible under FGA. Resolve the slug if not supplied.
        if slug is None:
            from ..models.workspace import Workspace
            row = db.query(Workspace.slug).filter(Workspace.id == workspace_id).first()
            slug = row[0] if row else None
        if slug:
            try:
                from ..rbac import fga
                fga.set_folder_workspace(folder.id, slug, parent_id=None)
            except Exception:
                pass
        return folder
    except Exception:
        db.rollback()
        return None
