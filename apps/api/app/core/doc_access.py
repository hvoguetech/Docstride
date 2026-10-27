"""Per-document access resolution — repo/workspace RBAC + DocumentShare grants (atlas #259).

Workspace documents (``repository_id`` NULL) reached through a repository's routes resolve by the
workspace rules instead (``_workspace_doc_role``, same as ``workspace_scoped._ws_doc_or_403``) — repo
membership never grants access to a workspace doc.

Effective role on a document, highest-wins:
  * repo member (owner / full-access role / confined grantee) -> "editor" (can edit unlocked docs)
  * a viewer|editor grant on the doc, or on any ANCESTOR folder of the doc's folder (recursive)
  * otherwise None (no access)

Read allowed for any non-None role; write requires "editor". Fail-closed: deny unless a
membership OR a valid grant is found. Editor is content-edit (+ submit-for-review) only — the
release gates (approve/lock/force-unlock/request-changes/AC-waive) are enforced elsewhere and
are never reached through a share grant.
"""

from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from .access import ensure_repo_access
from ..rbac import fga
from ..models.document import Folder
from ..models.document_share import DocumentShare


def _folder_and_ancestors(db: Session, repository_id, folder_id) -> set:
    """The folder plus every ancestor (walking parent_id up), within the repo. Empty if the
    doc is at the repo root (folder_id is None)."""
    if not folder_id:
        return set()
    parent = {
        f.id: f.parent_id
        for f in db.query(Folder).filter(Folder.repository_id == repository_id).all()
    }
    seen: set = set()
    cur = folder_id
    while cur and cur not in seen:
        seen.add(cur)
        cur = parent.get(cur)
    return seen


def share_role(db: Session, document, user) -> Optional[str]:
    """Best DocumentShare role for this user on the doc — a direct doc grant or a grant on
    any ancestor folder — or None. 'editor' outranks 'viewer'."""
    roles: list = []
    direct = (
        db.query(DocumentShare)
        .filter(DocumentShare.document_id == document.id, DocumentShare.user_id == user.id)
        .first()
    )
    if direct:
        roles.append(direct.role)

    folder_ids = _folder_and_ancestors(db, document.repository_id, document.folder_id)
    if folder_ids:
        for s in (
            db.query(DocumentShare)
            .filter(DocumentShare.folder_id.in_(folder_ids), DocumentShare.user_id == user.id)
            .all()
        ):
            roles.append(s.role)

    if not roles:
        return None
    return "editor" if "editor" in roles else "viewer"


def doc_scope(repository):
    """Filter clause for the documents a repository's routes can address: the repo's own docs plus
    its workspace's docs (repo-less, workspace-level). Agent-safety hardening A — lets the MCP
    document tools, which always go through ``/repos/{owner}/{repo}``, reach workspace documents."""
    from sqlalchemy import and_, or_
    from ..models.document import Document
    if not getattr(repository, "workspace_id", None):
        return Document.repository_id == repository.id
    return or_(Document.repository_id == repository.id,
               and_(Document.repository_id.is_(None), Document.workspace_id == repository.workspace_id))


def _workspace_doc_role(db: Session, document, user) -> Optional[str]:
    """Role on a workspace document — mirrors ``workspace_scoped._ws_doc_or_403``: the workspace
    owner/admin or the doc's author edit; else FGA editor/viewer on the doc (when on); else (FGA off)
    workspace members edit. Non-members get nothing."""
    from ..models.workspace import Workspace
    from ..rbac.enforcer import get_user_roles
    ws = db.query(Workspace).filter(Workspace.id == document.workspace_id).first()
    if ws is None:
        return None
    roles = get_user_roles(user.username, ws.slug) or []
    is_owner = ws.owner_id == user.id
    if is_owner or "admin" in roles or document.author_id == user.id:
        return "editor"
    if fga.enabled():
        u = fga.user_ref(user.username)
        if fga.check(u, "editor", fga.doc(document.id)):
            return "editor"
        if fga.check(u, "viewer", fga.doc(document.id)):
            return "viewer"
        return None
    return "editor" if roles else None


def visible_workspace_doc_ids(db: Session, workspace_id, user) -> Optional[set]:
    """Ids of the workspace's documents this user may see, or None meaning "all of them"."""
    from ..models.workspace import Workspace
    from ..rbac.enforcer import get_user_roles
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if ws is None:
        return set()
    roles = get_user_roles(user.username, ws.slug) or []
    if ws.owner_id == user.id or "admin" in roles:
        return None
    if fga.enabled():
        return set(fga.list_objects(fga.user_ref(user.username), "viewer", "document"))
    return None if roles else set()


def effective_role(db: Session, repository, document, user) -> Optional[str]:
    """'editor' | 'viewer' | None. Repo members resolve to 'editor' (they can edit unlocked
    docs, subject to the lock/readiness gates checked by the endpoint). Workspace documents
    resolve by the workspace rules."""
    if getattr(document, "repository_id", None) is None and getattr(document, "workspace_id", None):
        return _workspace_doc_role(db, document, user)
    # Repo membership ⇒ editor (unchanged — this preserves member⇒editor even under FGA).
    try:
        ensure_repo_access(repository, user, db)
        return "editor"
    except HTTPException:
        pass
    # Non-member share access. Resolve through FGA when enabled — this is what lets a
    # PUBLIC (user:*) or TEAM (group#member) grant, plus inherited folder shares, grant
    # access (the DB share table can't represent those). Falls back to the DB table when
    # FGA is off (prod today), so behavior there is unchanged.
    if fga.enabled():
        u = fga.user_ref(user.username)
        doc = fga.doc(document.id)
        if fga.check(u, "editor", doc):
            return "editor"
        if fga.check(u, "viewer", doc):
            return "viewer"
        return None
    return share_role(db, document, user)


def ensure_doc_read(db: Session, repository, document, user) -> str:
    """Raise 403 unless the user may READ the doc (member OR any grant). Returns the role."""
    role = effective_role(db, repository, document, user)
    if role is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    return role


def shared_doc_ids_in_repo(db: Session, repository, user) -> set:
    """Doc ids in this repo the user can reach via a share (direct doc grant, or any doc under
    a shared folder — recursively). Used to scope the doc list for a non-member grantee."""
    from ..models.document import Document

    # FGA path: the reverse index already accounts for per-user, team, public and inherited
    # folder shares. Scope its global viewer set to this repo's docs.
    if fga.enabled():
        visible = set(fga.list_objects(fga.user_ref(user.username), "viewer", "document"))
        if not visible:
            return set()
        return {
            did
            for (did,) in db.query(Document.id).filter(Document.repository_id == repository.id).all()
            if str(did) in visible
        }

    ids: set = set()
    for (did,) in (
        db.query(DocumentShare.document_id)
        .filter(DocumentShare.user_id == user.id, DocumentShare.document_id.isnot(None))
        .all()
    ):
        ids.add(did)

    shared_folder_roots = [
        fid for (fid,) in (
            db.query(DocumentShare.folder_id)
            .filter(DocumentShare.user_id == user.id, DocumentShare.folder_id.isnot(None))
            .all()
        )
    ]
    if shared_folder_roots:
        children: dict = {}
        for f in db.query(Folder).filter(Folder.repository_id == repository.id).all():
            children.setdefault(f.parent_id, []).append(f.id)
        expanded: set = set()
        stack = list(shared_folder_roots)
        while stack:
            fid = stack.pop()
            if fid in expanded:
                continue
            expanded.add(fid)
            stack.extend(children.get(fid, []))
        for (did,) in (
            db.query(Document.id)
            .filter(Document.repository_id == repository.id, Document.folder_id.in_(expanded))
            .all()
        ):
            ids.add(did)

    # Only docs actually in this repo.
    if not ids:
        return set()
    in_repo = {
        did for (did,) in (
            db.query(Document.id)
            .filter(Document.repository_id == repository.id, Document.id.in_(ids))
            .all()
        )
    }
    return in_repo


def ensure_doc_write(db: Session, repository, document, user) -> None:
    """Raise 403 unless the user may EDIT the doc (member OR editor grant). Viewers get 403."""
    if effective_role(db, repository, document, user) != "editor":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You have read-only (viewer) access to this document",
        )
