"""Folder API routes."""

import os
import io
import re
import uuid
import hashlib
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, status, UploadFile, File, Form
from fastapi.responses import FileResponse, StreamingResponse, RedirectResponse
from sqlalchemy import func, text
from sqlalchemy.orm import Session
from pydantic import BaseModel

from ..core.database import get_db
from ..core.access import ensure_repo_access
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..models.user import User
from ..models.repository import Repository
from ..models.document import Document, Folder
from ..models.file import FileAsset, FileVersion
from ..models.pdf_annotation import PdfAnnotation, ANNOTATION_TYPES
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


def folder_ltree_label(name: str, folder_id) -> str:
    """A UNIQUE, ltree-safe label for a folder: a sanitized-name prefix (keeps paths readable and
    preserves name ordering in ``ORDER BY path``) PLUS the folder's own id hex. The id suffix
    guarantees uniqueness, so two different names that sanitize to the same string ('My Docs' vs
    'My-Docs' → 'My_Docs') can no longer collide on ``path`` — a collision would otherwise make
    subtree queries + the reparent rebase match the wrong rows. Capped under LTREE's 256-byte limit."""
    safe = re.sub(r"[^A-Za-z0-9_]", "_", name or "") or "folder"
    return f"{safe[:200]}_{str(folder_id).replace('-', '')}"


def _build_path(db: Session, parent_id: Optional[str], name: str, folder_id) -> str:
    """Build an LTREE path as ``<parent.path>.<unique-label>`` (or just the label at root).
    ``folder_id`` makes the leaf label unique — see ``folder_ltree_label``."""
    label = folder_ltree_label(name, folder_id)
    if parent_id is None:
        return label
    parent = db.query(Folder).filter(Folder.id == parent_id).first()
    if parent and parent.path:
        return f"{parent.path}.{label}"
    return label


def move_folder_subtree(db: Session, old_path: str, new_path: str, *,
                        repository_id=None, workspace_id=None) -> None:
    """Rebase a folder AND all its descendants from ``old_path`` → ``new_path`` in ONE LTREE update.
    ``subpath(path, nlevel(old))`` yields the empty label-path for the folder itself and the trailing
    labels for each descendant, so ``new || tail`` relocates the whole subtree at once. Call before
    commit, then refresh the moved folder. No-op when the path is unchanged. Shared by the repo and
    workspace folder-update endpoints.

    MUST be tenant-scoped: LTREE paths are NOT globally unique (two workspaces can each have a root
    ``Docs``), so a bare ``path <@ old`` would rebase another tenant's subtree too. Pass the moved
    folder's ``repository_id`` OR ``workspace_id`` to confine the update to its own tenant."""
    if not old_path or old_path == new_path:
        return
    if repository_id is None and workspace_id is None:
        raise ValueError("move_folder_subtree requires a tenant scope (repository_id or workspace_id)")
    # Use CAST(:p AS ltree), NOT :p::ltree — the `::` cast shorthand collides with SQLAlchemy's
    # `:param` bind syntax and leaves the placeholder unsubstituted.
    conds = ["path <@ CAST(:old AS ltree)"]
    params = {"new": new_path, "old": old_path}
    if repository_id is not None:
        conds.append("repository_id = :repo")
        params["repo"] = str(repository_id)
    if workspace_id is not None:
        conds.append("workspace_id = :ws")
        params["ws"] = str(workspace_id)
    # CASE, because subpath(path, nlevel(old)) raises "invalid positions" for the folder's OWN row
    # (offset == nlevel); descendants have a longer path so the offset is valid and yields their tail.
    db.execute(
        text("UPDATE folders SET path = CASE "
             "WHEN path = CAST(:old AS ltree) THEN CAST(:new AS ltree) "
             "ELSE CAST(:new AS ltree) || subpath(path, nlevel(CAST(:old AS ltree))) END "
             f"WHERE {' AND '.join(conds)}"),
        params,
    )


def _unique_sibling_name(db: Session, parent_id, base: str, *,
                         repository_id=None, workspace_id=None) -> str:
    """A folder name under ``parent_id`` that doesn't collide with existing siblings — auto-rename
    'X' → 'X (2)' → 'X (3)'. Honors the (parent_id, name) unique constraint (uq_folder_parent_name)."""
    q = db.query(Folder.name).filter(Folder.parent_id == parent_id)
    if repository_id is not None:
        q = q.filter(Folder.repository_id == repository_id)
    if workspace_id is not None:
        q = q.filter(Folder.workspace_id == workspace_id)
    existing = {n for (n,) in q.all()}
    if base not in existing:
        return base
    i = 2
    while f"{base} ({i})" in existing:
        i += 1
    return f"{base} ({i})"


def merge_folder(db: Session, source: "Folder", target: "Folder", *,
                 repository_id=None, workspace_id=None, workspace_slug=None) -> None:
    """Merge ``source`` INTO ``target``: move source's child folders (whole subtrees, auto-renaming on
    name collision), its documents, and its files under ``target``, then delete the now-empty source.
    Tenant-scoped. The CALLER must validate scope + that target isn't source or inside its subtree."""
    from ..rbac import fga
    scope = {"repository_id": repository_id} if repository_id is not None else {"workspace_id": workspace_id}

    for cf in db.query(Folder).filter(Folder.parent_id == source.id).all():
        name = _unique_sibling_name(db, target.id, cf.name,
                                    repository_id=repository_id, workspace_id=workspace_id)
        old_path = str(cf.path)
        cf.name = name
        cf.parent_id = target.id
        new_path = f"{str(target.path)}.{folder_ltree_label(name, cf.id)}"
        db.flush()
        move_folder_subtree(db, old_path, new_path, **scope)   # rebase the child's whole subtree
        try:  # FGA placement re-point (no-op while off)
            if repository_id is not None:
                fga.set_folder_placement(cf.id, repository_id, parent_id=target.id)
            elif workspace_slug:
                fga.set_folder_workspace(cf.id, workspace_slug, parent_id=target.id)
        except Exception:
            pass

    # Documents + files have no per-folder name uniqueness, so a straight re-point is safe.
    db.query(Document).filter(Document.folder_id == source.id).update(
        {Document.folder_id: target.id}, synchronize_session=False)
    db.query(FileAsset).filter(FileAsset.folder_id == source.id).update(
        {FileAsset.folder_id: target.id}, synchronize_session=False)

    db.delete(source)   # now empty of subfolders, docs, and files
    db.commit()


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

    new_id = uuid.uuid4()  # id first so the path's leaf label can embed it (uniqueness)
    path = _build_path(db, str(folder_data.parent_id) if folder_data.parent_id else None,
                       folder_data.name, new_id)

    folder = Folder(
        id=new_id,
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


# ── PDF annotations (DMS content-capture: PDF manager overlay + burn-in) ──────

class AnnotationInput(BaseModel):
    """Create/replace a PDF overlay annotation. Coords are normalized to the page (0..1,
    origin top-left)."""
    page: int = 0
    type: str = "note"          # highlight | note | text
    x: float = 0.0
    y: float = 0.0
    w: float = 0.0
    h: float = 0.0
    color: Optional[str] = None
    body: Optional[str] = None


class AnnotationPatch(BaseModel):
    """Edit an annotation's placement/content. Omitted fields are unchanged."""
    x: Optional[float] = None
    y: Optional[float] = None
    w: Optional[float] = None
    h: Optional[float] = None
    color: Optional[str] = None
    body: Optional[str] = None


def _clamp01(v: float) -> float:
    return 0.0 if v < 0 else 1.0 if v > 1 else float(v)


def _current_version(asset: FileAsset, db: Session) -> Optional[FileVersion]:
    version = None
    if asset.current_version_id:
        version = db.query(FileVersion).filter(FileVersion.id == asset.current_version_id).first()
    if version is None:
        version = db.query(FileVersion).filter(
            FileVersion.file_asset_id == asset.id,
        ).order_by(FileVersion.version_number.desc()).first()
    return version


def _serialize_annotation(a: PdfAnnotation) -> dict:
    return {
        "id": str(a.id),
        "file_asset_id": str(a.file_asset_id),
        "page": a.page,
        "type": a.type,
        "x": a.x, "y": a.y, "w": a.w, "h": a.h,
        "color": a.color,
        "body": a.body,
        "author_id": str(a.author_id) if a.author_id else None,
        "author_username": a.author.username if getattr(a, "author", None) else None,
        "created_at": a.created_at.isoformat() if a.created_at else None,
    }


@router.get("/files/{file_id}/annotations")
async def list_annotations(
    owner: str,
    repo: str,
    file_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List the overlay annotations on a PDF file (any repo member with access)."""
    _repository, asset = _get_file_or_404(owner, repo, file_id, db, current_user)
    rows = db.query(PdfAnnotation).filter(
        PdfAnnotation.file_asset_id == asset.id,
    ).order_by(PdfAnnotation.page, PdfAnnotation.created_at).all()
    return {"annotations": [_serialize_annotation(a) for a in rows]}


@router.post("/files/{file_id}/annotations", status_code=status.HTTP_201_CREATED)
async def create_annotation(
    owner: str,
    repo: str,
    file_id: str,
    data: AnnotationInput,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Add an overlay annotation to a PDF page. The original file is never modified."""
    _repository, asset = _get_file_or_404(owner, repo, file_id, db, current_user)
    atype = (data.type or "note").lower()
    if atype not in ANNOTATION_TYPES:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail=f"type must be one of {', '.join(ANNOTATION_TYPES)}")
    version = _current_version(asset, db)
    ann = PdfAnnotation(
        file_asset_id=asset.id,
        version_number=version.version_number if version else None,
        page=max(0, int(data.page)),
        type=atype,
        x=_clamp01(data.x), y=_clamp01(data.y), w=_clamp01(data.w), h=_clamp01(data.h),
        color=(data.color or None),
        body=(data.body or None),
        author_id=current_user.id,
    )
    db.add(ann)
    db.commit()
    db.refresh(ann)
    return _serialize_annotation(ann)


@router.patch("/files/{file_id}/annotations/{ann_id}")
async def update_annotation(
    owner: str,
    repo: str,
    file_id: str,
    ann_id: str,
    data: AnnotationPatch,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Move or edit an annotation (placement / color / body)."""
    _repository, asset = _get_file_or_404(owner, repo, file_id, db, current_user)
    ann = db.query(PdfAnnotation).filter(
        PdfAnnotation.id == ann_id, PdfAnnotation.file_asset_id == asset.id,
    ).first()
    if not ann:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Annotation not found")
    fields = data.model_dump(exclude_unset=True)
    for k in ("x", "y", "w", "h"):
        if k in fields and fields[k] is not None:
            setattr(ann, k, _clamp01(fields[k]))
    if "color" in fields:
        ann.color = fields["color"] or None
    if "body" in fields:
        ann.body = fields["body"] or None
    db.commit()
    db.refresh(ann)
    return _serialize_annotation(ann)


@router.delete("/files/{file_id}/annotations/{ann_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_annotation(
    owner: str,
    repo: str,
    file_id: str,
    ann_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete an overlay annotation."""
    _repository, asset = _get_file_or_404(owner, repo, file_id, db, current_user)
    ann = db.query(PdfAnnotation).filter(
        PdfAnnotation.id == ann_id, PdfAnnotation.file_asset_id == asset.id,
    ).first()
    if ann:
        db.delete(ann)
        db.commit()
    return None


@router.get("/files/{file_id}/annotations/export")
async def export_annotated_pdf(
    owner: str,
    repo: str,
    file_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Burn the overlay annotations into a flattened copy of the PDF and stream it (the original
    is left untouched)."""
    _repository, asset = _get_file_or_404(owner, repo, file_id, db, current_user)
    version = _current_version(asset, db)
    if version is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File content not found")
    if (version.mime_type or "").lower() != "application/pdf" and not asset.name.lower().endswith(".pdf"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="File is not a PDF")

    try:
        src = blob_store.get_bytes(version.storage_key)
    except Exception:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File content not found")

    rows = db.query(PdfAnnotation).filter(PdfAnnotation.file_asset_id == asset.id).all()
    from ..services.pdf_annotate import burn_in
    flattened = burn_in(src, [{
        "page": a.page, "type": a.type, "x": a.x, "y": a.y, "w": a.w, "h": a.h,
        "color": a.color, "body": a.body,
    } for a in rows])

    out_name = asset.name[:-4] if asset.name.lower().endswith(".pdf") else asset.name
    return StreamingResponse(
        io.BytesIO(flattened),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{out_name}-annotated.pdf"'},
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
    """Rename and/or reparent a folder. Reparenting moves the whole subtree (LTREE path rebased)
    with cycle + duplicate-name guards; access follows the new parent via the FGA placement edge."""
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
    reparenting = "parent_id" in update_dict
    new_parent_id = update_dict.get("parent_id") if reparenting else folder.parent_id
    new_name = update_dict.get("name") or folder.name
    old_path = str(folder.path)

    # Validate the destination + guard against cycles (can't move a folder into itself/a descendant).
    if reparenting and new_parent_id is not None:
        if str(new_parent_id) == str(folder.id):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                detail="A folder can't be moved into itself")
        new_parent = db.query(Folder).filter(
            Folder.id == new_parent_id, Folder.repository_id == repository.id).first()
        if not new_parent:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                                detail="Destination folder not found in this repository")
        parent_path = str(new_parent.path)
        if parent_path == old_path or parent_path.startswith(old_path + "."):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                detail="A folder can't be moved into one of its own subfolders")

    # Duplicate name under the destination parent.
    existing = db.query(Folder).filter(
        Folder.repository_id == repository.id,
        Folder.parent_id == new_parent_id,
        Folder.name == new_name,
        Folder.id != folder.id,
    ).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A folder with this name already exists in the same location",
        )

    new_path = _build_path(db, str(new_parent_id) if new_parent_id else None, new_name, folder.id)
    folder.name = new_name
    folder.parent_id = new_parent_id
    db.flush()  # persist name/parent_id before the raw subtree path rebase
    move_folder_subtree(db, old_path, new_path, repository_id=repository.id)  # subtree, tenant-scoped

    if reparenting:
        try:  # FGA: re-point folder#parent so access follows the new location. No-op while off.
            from ..rbac import fga
            fga.set_folder_placement(folder.id, repository.id, parent_id=new_parent_id)
        except Exception:
            pass

    db.commit()
    db.refresh(folder)

    return FolderResponse.model_validate(folder)


@router.post("/{folder_id}/merge", response_model=FolderResponse)
async def merge_folder_endpoint(
    owner: str,
    repo: str,
    folder_id: str,
    into: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Merge this folder INTO ``into``: its subfolders/documents/files move under the target (folders
    auto-renamed on name collision), then this folder is deleted. Returns the target."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    source = db.query(Folder).filter(
        Folder.id == folder_id, Folder.repository_id == repository.id).first()
    if not source:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Folder not found")
    target = db.query(Folder).filter(
        Folder.id == into, Folder.repository_id == repository.id).first()
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail="Destination folder not found in this repository")
    if str(source.id) == str(target.id):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="A folder can't be merged into itself")
    tpath, spath = str(target.path), str(source.path)
    if tpath == spath or tpath.startswith(spath + "."):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="A folder can't be merged into one of its own subfolders")
    merge_folder(db, source, target, repository_id=repository.id)
    db.refresh(target)
    return FolderResponse.model_validate(target)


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
