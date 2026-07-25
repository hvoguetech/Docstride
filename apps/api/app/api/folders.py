"""Folder API routes."""

import os
import io
import uuid
import hashlib
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, status, UploadFile, File, Form
from fastapi.responses import FileResponse, StreamingResponse, RedirectResponse
from sqlalchemy import func
from sqlalchemy.orm import Session
from pydantic import BaseModel

from ..core.database import get_db
from ..core.access import ensure_repo_access
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..models.user import User
from ..models.repository import Repository
from ..models.document import Document, Folder
from ..models.file import FileAsset, FileVersion
from ..models.document_share import DocumentShare, SHARE_ROLES
from ..rbac.enforcer import get_user_roles
from ..services import activity_log
from ..services.event_bus import event_bus
from ..services.object_store import blob_store, make_key
from ..schemas.document import (
    FolderCreate,
    FolderUpdate,
    FolderResponse,
    DocumentResponse,
)

router = APIRouter()

# Legacy local uploads dir — retained ONLY to still serve files written to disk
# before the object-store migration. New uploads go to the shared object store
# (blob_store / S3); local disk is ephemeral on Railway and not shared across
# replicas or redeploys, so files stored there vanished or 404'd on download.
UPLOAD_DIR = os.environ.get("UPLOAD_DIR", "/app/uploads")


def _serialize_file(f: FileAsset) -> dict:
    """Serialize a FileAsset into the same shape GET /files returns."""
    return {
        "id": str(f.id),
        "name": f.name,
        "folderId": str(f.folder_id) if f.folder_id else None,
        "mimeType": f.name.rsplit(".", 1)[-1] if "." in f.name else "unknown",
        "uploadedBy": str(f.uploader_id),
        "createdAt": str(f.created_at),
    }


def get_repository_or_404(owner: str, repo: str, db: Session, current_user: User) -> Repository:
    """Get repository and check permissions."""
    repository = db.query(Repository)\
        .join(User, Repository.owner_id == User.id)\
        .filter(User.username == owner, Repository.name == repo)\
        .first()

    if not repository:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Repository not found"
        )

    ensure_repo_access(repository, current_user, db)

    return repository


def _build_path(db: Session, parent_id: Optional[str], name: str) -> str:
    """Build an LTREE-compatible path string for a folder."""
    # Sanitize name for ltree: only alphanumeric and underscores
    safe_name = "".join(c if c.isalnum() or c == "_" else "_" for c in name)
    if not safe_name:
        safe_name = "folder"

    if parent_id is None:
        return safe_name

    parent = db.query(Folder).filter(Folder.id == parent_id).first()
    if parent and parent.path:
        return f"{parent.path}.{safe_name}"
    return safe_name


# ── Folder CRUD ────────────────────────────────────────────────────────────


@router.get("", response_model=list[FolderResponse])
async def list_folders(
    owner: str,
    repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),  # read + org action — agents may list/organize
):
    """List all folders in a repository."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    folders = db.query(Folder).filter(
        Folder.repository_id == repository.id,
    ).order_by(Folder.path).all()

    return [FolderResponse.model_validate(f) for f in folders]


@router.post("", response_model=FolderResponse, status_code=status.HTTP_201_CREATED)
async def create_folder(
    owner: str,
    repo: str,
    folder_data: FolderCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),  # org action — agents may organize docs
):
    """Create a new folder."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    # Validate parent folder belongs to same repository
    if folder_data.parent_id is not None:
        parent = db.query(Folder).filter(
            Folder.id == folder_data.parent_id,
            Folder.repository_id == repository.id,
        ).first()
        if not parent:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Parent folder not found in this repository",
            )

    # Check for duplicate name under the same parent
    existing = db.query(Folder).filter(
        Folder.repository_id == repository.id,
        Folder.parent_id == folder_data.parent_id,
        Folder.name == folder_data.name,
    ).first()

    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A folder with this name already exists in the same location",
        )

    path = _build_path(db, str(folder_data.parent_id) if folder_data.parent_id else None, folder_data.name)

    folder = Folder(
        repository_id=repository.id,
        parent_id=folder_data.parent_id,
        name=folder_data.name,
        path=path,
    )
    db.add(folder)
    db.commit()
    db.refresh(folder)

    try:  # FGA placement: folder#repository (+ folder#parent). No-op while off.
        from ..rbac import fga
        fga.set_folder_placement(folder.id, repository.id, parent_id=folder_data.parent_id)
    except Exception:
        pass

    return FolderResponse.model_validate(folder)


@router.get("/files")
async def list_files(
    owner: str,
    repo: str,
    folder_id: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List file assets in the repository."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    query = db.query(FileAsset).filter(FileAsset.repository_id == repository.id)
    if folder_id:
        query = query.filter(FileAsset.folder_id == folder_id)

    files = query.order_by(FileAsset.name).all()

    return [_serialize_file(f) for f in files]


@router.post("/files", status_code=status.HTTP_201_CREATED)
async def upload_file(
    owner: str,
    repo: str,
    file: UploadFile = File(...),
    folder_id: Optional[str] = Form(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Upload a file: persist a FileAsset + first FileVersion and store the bytes."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    # Validate folder if supplied
    if folder_id:
        folder = db.query(Folder).filter(
            Folder.id == folder_id,
            Folder.repository_id == repository.id,
        ).first()
        if not folder:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Folder not found in this repository",
            )

    # Persist bytes to the shared object store (S3), NOT local disk — mirrors
    # services/attachments.py. Local disk is ephemeral on Railway and per-replica,
    # so disk-backed files were lost on redeploy and 404'd from other replicas.
    contents = await file.read()
    checksum = hashlib.sha256(contents).hexdigest()
    mime_type = file.content_type or "application/octet-stream"
    name = file.filename or "untitled"
    storage_key = make_key(f"files/{repository.id}/{uuid.uuid4()}", name)
    blob_store.put_bytes(storage_key, contents, mime_type)

    # Same-name upload = new version (mirrors create_document Option B): if an asset with the
    # same (repository, folder, name) already exists, append a new FileVersion to it instead
    # of creating a duplicate asset.
    existing = db.query(FileAsset).filter(
        FileAsset.repository_id == repository.id,
        FileAsset.name == name,
        (FileAsset.folder_id == folder_id) if folder_id else FileAsset.folder_id.is_(None),
    ).first()

    if existing is not None:
        asset = existing
    else:
        asset = FileAsset(
            repository_id=repository.id,
            folder_id=folder_id if folder_id else None,
            name=name,
            uploader_id=current_user.id,
        )
        db.add(asset)
        db.flush()

    next_version = (db.query(func.max(FileVersion.version_number))
                    .filter(FileVersion.file_asset_id == asset.id).scalar() or 0) + 1
    version = FileVersion(
        file_asset_id=asset.id,
        version_number=next_version,
        storage_key=storage_key,
        mime_type=mime_type,
        size_bytes=len(contents),
        checksum=checksum,
        uploader_id=current_user.id,
    )
    db.add(version)
    db.flush()

    asset.current_version_id = version.id
    db.commit()
    db.refresh(asset)

    # Emit automation event so file_uploaded rules fire.
    await event_bus.emit("file_uploaded", {
        "file": {
            "id": str(asset.id),
            "name": asset.name,
            "mime_type": mime_type,
            "size_bytes": len(contents),
            "folder": {"id": str(asset.folder_id)} if asset.folder_id else None,
        },
        "actor": {"id": str(current_user.id), "username": current_user.username},
        "repository": {"id": str(repository.id), "name": repository.name},
    })

    return _serialize_file(asset)


class FileUpdate(BaseModel):
    """Rename (name) and/or move (folder_id) a file asset. Omitted fields are unchanged;
    folder_id may be set to null to move the file to the repository root."""
    name: Optional[str] = None
    folder_id: Optional[str] = None


def _get_file_or_404(owner: str, repo: str, file_id: str, db: Session, current_user: User):
    repository = get_repository_or_404(owner, repo, db, current_user)
    asset = db.query(FileAsset).filter(
        FileAsset.id == file_id,
        FileAsset.repository_id == repository.id,
    ).first()
    if not asset:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found")
    return repository, asset


@router.patch("/files/{file_id}")
async def update_file(
    owner: str,
    repo: str,
    file_id: str,
    data: FileUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Rename and/or move a file. ``folder_id`` is sent only when moving; pass JSON null to
    move to root. A new name/location must not collide with another file there."""
    repository, asset = _get_file_or_404(owner, repo, file_id, db, current_user)

    fields = data.model_dump(exclude_unset=True)
    new_name = asset.name
    new_folder = asset.folder_id
    if "name" in fields and fields["name"] and fields["name"].strip():
        new_name = fields["name"].strip()
    if "folder_id" in fields:
        target = fields["folder_id"]
        if target:
            folder = db.query(Folder).filter(
                Folder.id == target, Folder.repository_id == repository.id,
            ).first()
            if not folder:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                                    detail="Target folder not found in this repository")
            new_folder = target
        else:
            new_folder = None

    # Guard against a same-name collision at the destination (excluding this asset).
    clash = db.query(FileAsset).filter(
        FileAsset.repository_id == repository.id,
        FileAsset.name == new_name,
        FileAsset.id != asset.id,
        (FileAsset.folder_id == new_folder) if new_folder else FileAsset.folder_id.is_(None),
    ).first()
    if clash is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="A file with this name already exists in the destination")

    asset.name = new_name
    asset.folder_id = new_folder
    db.commit()
    db.refresh(asset)
    return _serialize_file(asset)


@router.delete("/files/{file_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_file(
    owner: str,
    repo: str,
    file_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a file asset and all its versions (the stored blobs are best-effort removed)."""
    repository, asset = _get_file_or_404(owner, repo, file_id, db, current_user)
    versions = db.query(FileVersion).filter(FileVersion.file_asset_id == asset.id).all()
    for v in versions:
        if not v.storage_key:
            continue
        try:
            if os.path.isabs(v.storage_key) and os.path.exists(v.storage_key):
                os.remove(v.storage_key)          # legacy local blob
            else:
                blob_store.delete(v.storage_key)   # object-store (S3) blob
        except Exception:
            pass  # best-effort blob cleanup; the DB rows are the source of truth
    # Drop the asset's pointer first so the version FK can be removed, then delete rows.
    asset.current_version_id = None
    db.flush()
    for v in versions:
        db.delete(v)
    db.delete(asset)
    db.commit()
    return


@router.get("/files/{file_id}/download")
async def download_file(
    owner: str,
    repo: str,
    file_id: str,
    inline: bool = False,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Stream the stored bytes of a file's current version.

    ``inline=true`` forces the bytes to be streamed *through the API* (skipping the
    presigned-URL redirect) so the in-app file viewer can fetch them same-origin with its
    Authorization header — a browser ``<iframe>``/``fetch`` can't attach that header to a
    cross-origin presigned URL, and this avoids depending on the bucket's CORS config.
    """
    repository = get_repository_or_404(owner, repo, db, current_user)

    asset = db.query(FileAsset).filter(
        FileAsset.id == file_id,
        FileAsset.repository_id == repository.id,
    ).first()
    if not asset:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="File not found",
        )

    version = None
    if asset.current_version_id:
        version = db.query(FileVersion).filter(
            FileVersion.id == asset.current_version_id,
        ).first()
    if version is None:
        # Fall back to the latest version if the pointer is unset.
        version = db.query(FileVersion).filter(
            FileVersion.file_asset_id == asset.id,
        ).order_by(FileVersion.version_number.desc()).first()

    if version is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="File content not found",
        )

    # Legacy files written to local disk before the S3 migration — serve directly
    # if the bytes still happen to be present on this container.
    if os.path.isabs(version.storage_key) and os.path.exists(version.storage_key):
        return FileResponse(
            path=version.storage_key,
            media_type=version.mime_type,
            filename=asset.name,
            content_disposition_type="inline" if inline else "attachment",
        )

    # S3-backed (current): redirect to a presigned URL when the driver supports it,
    # otherwise stream the bytes through the API. The in-app viewer passes inline=true to
    # force same-origin streaming (see the docstring).
    presigned = None
    if not inline:
        try:
            presigned = blob_store.presign_get(version.storage_key, download_name=asset.name)
        except Exception:
            presigned = None
    if presigned:
        return RedirectResponse(presigned)

    try:
        data = blob_store.get_bytes(version.storage_key)
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="File content not found",
        )
    return StreamingResponse(
        io.BytesIO(data),
        media_type=version.mime_type,
        headers={"Content-Disposition": f'inline; filename="{asset.name}"'},
    )


@router.get("/{folder_id}", response_model=FolderResponse)
async def get_folder(
    owner: str,
    repo: str,
    folder_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get folder details."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    folder = db.query(Folder).filter(
        Folder.id == folder_id,
        Folder.repository_id == repository.id,
    ).first()

    if not folder:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Folder not found",
        )

    return FolderResponse.model_validate(folder)


@router.get("/{folder_id}/contents")
async def get_folder_contents(
    owner: str,
    repo: str,
    folder_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List child folders and documents inside a folder."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    folder = db.query(Folder).filter(
        Folder.id == folder_id,
        Folder.repository_id == repository.id,
    ).first()

    if not folder:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Folder not found",
        )

    # Child folders (direct children only)
    child_folders = db.query(Folder).filter(
        Folder.parent_id == folder.id,
    ).order_by(Folder.name).all()

    # Documents in this folder
    documents = db.query(Document).filter(
        Document.folder_id == folder.id,
    ).order_by(Document.updated_at.desc()).all()

    return {
        "folder": FolderResponse.model_validate(folder),
        "folders": [FolderResponse.model_validate(f) for f in child_folders],
        "documents": [DocumentResponse.model_validate(d) for d in documents],
    }


@router.patch("/{folder_id}", response_model=FolderResponse)
async def update_folder(
    owner: str,
    repo: str,
    folder_id: str,
    folder_data: FolderUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Rename a folder."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    folder = db.query(Folder).filter(
        Folder.id == folder_id,
        Folder.repository_id == repository.id,
    ).first()

    if not folder:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Folder not found",
        )

    update_dict = folder_data.model_dump(exclude_unset=True)

    if "name" in update_dict:
        new_name = update_dict["name"]

        # Check for duplicate name under the same parent
        existing = db.query(Folder).filter(
            Folder.repository_id == repository.id,
            Folder.parent_id == folder.parent_id,
            Folder.name == new_name,
            Folder.id != folder.id,
        ).first()

        if existing:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A folder with this name already exists in the same location",
            )

        folder.name = new_name
        # Rebuild path
        folder.path = _build_path(
            db,
            str(folder.parent_id) if folder.parent_id else None,
            new_name,
        )

    db.commit()
    db.refresh(folder)

    return FolderResponse.model_validate(folder)


@router.delete("/{folder_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_folder(
    owner: str,
    repo: str,
    folder_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a folder. Fails if the folder still contains documents or sub-folders."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    folder = db.query(Folder).filter(
        Folder.id == folder_id,
        Folder.repository_id == repository.id,
    ).first()

    if not folder:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Folder not found",
        )

    # Check if folder contains sub-folders
    child_count = db.query(Folder).filter(Folder.parent_id == folder.id).count()
    if child_count > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot delete folder: it contains sub-folders",
        )

    # Check if folder contains documents
    doc_count = db.query(Document).filter(Document.folder_id == folder.id).count()
    if doc_count > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot delete folder: it contains documents",
        )

    db.delete(folder)
    db.commit()


# ── Per-folder sharing (viewer / editor grants) — atlas #259 ─────────────────
# A folder share cascades (recursively) to every doc under it. Managed by the repo owner
# or a workspace owner/admin (folders have no author).

class FolderShareRequest(BaseModel):
    username: Optional[str] = None
    team_id: Optional[str] = None
    public: bool = False
    role: str = "viewer"  # viewer | editor


def _can_manage_folder_shares(repository: Repository, owner: str, current_user: User, db: Session) -> bool:
    if repository.owner_id == current_user.id:
        return True
    roles = get_user_roles(current_user.username, owner) or []
    return any(r in ("owner", "admin") for r in roles)


def _folder_or_404(owner: str, repo: str, folder_id: str, db: Session, current_user: User):
    repository = get_repository_or_404(owner, repo, db, current_user)
    folder = db.query(Folder).filter(
        Folder.id == folder_id, Folder.repository_id == repository.id).first()
    if not folder:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Folder not found")
    return repository, folder


def _fshare_row(db: Session, share: DocumentShare) -> dict:
    grantee = db.query(User).filter(User.id == share.user_id).first()
    return {"id": str(share.id), "user_id": str(share.user_id),
            "username": grantee.username if grantee else None, "role": share.role,
            "created_at": str(share.created_at), "kind": "user"}


def _fga_extra_folder_share_rows(db: Session, folder_id: str) -> list:
    """Team + workspace-public grants on a folder — FGA-only (no DB row). Empty when off."""
    from ..rbac import fga
    from ..models.team import Team

    rows = []
    for g in fga.list_object_grants(fga.folder(folder_id)):
        u = g["user"]
        if g["role"] == "workspace" or u == "user:*":
            rows.append({"id": "public", "user_id": "public", "username": "Anyone in the workspace",
                         "role": "viewer", "created_at": None, "kind": "public"})
        elif u.startswith("group:") and u.endswith("#member"):
            tid = u[len("group:"):-len("#member")]
            team = db.query(Team).filter(Team.id == tid).first()
            rows.append({"id": f"team:{tid}", "user_id": f"team:{tid}",
                         "username": f"Team: {team.name}" if team else f"Team {tid}",
                         "role": g["role"], "created_at": None, "kind": "team"})
    return rows


@router.get("/{folder_id}/shares")
async def list_folder_shares(
    owner: str, repo: str, folder_id: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """List a folder's share grants (its docs inherit them recursively)."""
    repository, folder = _folder_or_404(owner, repo, folder_id, db, current_user)
    if not _can_manage_folder_shares(repository, owner, current_user, db):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only the repo owner or a workspace owner/admin can view folder shares")
    return [_fshare_row(db, s) for s in
            db.query(DocumentShare).filter(DocumentShare.folder_id == folder_id).all()] \
        + _fga_extra_folder_share_rows(db, folder_id)


@router.post("/{folder_id}/shares", status_code=status.HTTP_201_CREATED)
async def add_folder_share(
    owner: str, repo: str, folder_id: str, data: FolderShareRequest,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Share a folder with a teammate; its docs (recursively) inherit the grant. Idempotent
    per (folder, user)."""
    if data.role not in SHARE_ROLES:
        raise HTTPException(status_code=422, detail=f"role must be one of {SHARE_ROLES}")
    repository, folder = _folder_or_404(owner, repo, folder_id, db, current_user)
    if not _can_manage_folder_shares(repository, owner, current_user, db):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only the repo owner or a workspace owner/admin can share a folder")

    # Public / team grants live ONLY in FGA (no DB row) — require the service enabled.
    if data.public or data.team_id:
        from ..rbac import fga
        from ..models.team import Team
        from ..models.workspace import Workspace
        if not fga.enabled():
            raise HTTPException(status_code=400, detail="Public and team sharing require FGA enabled")
        if not repository.workspace_id:
            raise HTTPException(status_code=400, detail="This project is not in a workspace")
        if data.public:
            if data.role != "viewer":
                raise HTTPException(status_code=422, detail="Public sharing is viewer-only")
            wsp = db.query(Workspace).filter(Workspace.id == repository.workspace_id).first()
            try:
                fga.share_folder_workspace(folder_id, wsp.slug)
            except Exception:
                raise HTTPException(status_code=502, detail="Failed to write the share")
            row = {"id": "public", "user_id": "public", "username": "Anyone in the workspace",
                   "role": "viewer", "created_at": None, "kind": "public"}
        else:
            team = db.query(Team).filter(
                Team.id == data.team_id, Team.workspace_id == repository.workspace_id).first()
            if not team:
                raise HTTPException(status_code=404, detail="Team not found in this workspace")
            try:
                fga.unshare_folder(folder_id, "editor" if data.role == "viewer" else "viewer", group=str(team.id))
                fga.share_folder(folder_id, data.role, group=str(team.id))
            except Exception:
                raise HTTPException(status_code=502, detail="Failed to write the share")
            row = {"id": f"team:{team.id}", "user_id": f"team:{team.id}", "username": f"Team: {team.name}",
                   "role": data.role, "created_at": None, "kind": "team"}
        activity_log.record_event(
            db, "folder_shared", repository_id=repository.id,
            actor=current_user.username, actor_id=current_user.id,
            new_value=str(row["username"]), comment=folder.name)
        return row

    # Resolve by email (contains @) or username — the dialog invites by 'username or email'.
    _ident = (data.username or "").strip()
    if "@" in _ident:
        from sqlalchemy import func as _func
        target = db.query(User).filter(_func.lower(User.email) == _ident.lower()).first()
    else:
        target = db.query(User).filter(User.username == _ident).first()
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target user not found")
    existing = db.query(DocumentShare).filter(
        DocumentShare.folder_id == folder_id, DocumentShare.user_id == target.id).first()
    old_role = existing.role if existing else None
    if existing:
        existing.role = data.role
        share = existing
    else:
        share = DocumentShare(folder_id=folder_id, user_id=target.id, role=data.role,
                              granted_by=current_user.id)
        db.add(share)
    db.commit()
    db.refresh(share)
    try:  # mirror the folder share into FGA (no-op while off)
        from ..rbac import fga
        if old_role and old_role != data.role:
            fga.unshare_folder(folder_id, old_role, username=target.username, mirror=True)
        fga.share_folder(folder_id, data.role, username=target.username, mirror=True)
    except Exception:
        pass
    activity_log.record_event(
        db, "folder_shared", repository_id=repository.id,
        actor=current_user.username, actor_id=current_user.id,
        new_value=f"{target.username}:{data.role}", comment=folder.name)
    return _fshare_row(db, share)


@router.delete("/{folder_id}/shares/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_folder_share(
    owner: str, repo: str, folder_id: str, user_id: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    """Revoke a folder share (removes inherited access to its docs immediately)."""
    repository, folder = _folder_or_404(owner, repo, folder_id, db, current_user)
    if not _can_manage_folder_shares(repository, owner, current_user, db):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only the repo owner or a workspace owner/admin can revoke folder shares")

    # FGA-only grants (public / team) — no DB row.
    if user_id == "public" or user_id.startswith("team:"):
        from ..rbac import fga
        from ..models.workspace import Workspace
        try:
            if user_id == "public":
                wsp = db.query(Workspace).filter(Workspace.id == repository.workspace_id).first() if repository.workspace_id else None
                if wsp:
                    fga.unshare_folder_workspace(folder_id, wsp.slug)
            else:
                tid = user_id[len("team:"):]
                for r in ("viewer", "editor"):
                    fga.unshare_folder(folder_id, r, group=tid)
        except Exception:
            pass
        activity_log.record_event(
            db, "folder_unshared", repository_id=repository.id,
            actor=current_user.username, actor_id=current_user.id,
            new_value=user_id, comment=folder.name)
        return

    row = db.query(DocumentShare).filter(
        DocumentShare.folder_id == folder_id, DocumentShare.user_id == user_id).first()
    revoked_role = row.role if row else None
    db.query(DocumentShare).filter(
        DocumentShare.folder_id == folder_id, DocumentShare.user_id == user_id).delete()
    db.commit()
    if revoked_role:
        try:  # mirror the revoke into FGA (no-op while off)
            from ..rbac import fga
            u = db.query(User).filter(User.id == user_id).first()
            if u:
                fga.unshare_folder(folder_id, revoked_role, username=u.username, mirror=True)
        except Exception:
            pass
    activity_log.record_event(
        db, "folder_unshared", repository_id=repository.id,
        actor=current_user.username, actor_id=current_user.id,
        new_value=str(user_id), comment=folder.name)
