"""Folder API routes."""

from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..middleware.auth import get_current_user
from ..models.user import User
from ..models.repository import Repository
from ..models.document import Document, Folder
from ..models.file import FileAsset
from ..schemas.document import (
    FolderCreate,
    FolderUpdate,
    FolderResponse,
    DocumentResponse,
)

router = APIRouter()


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

    if repository.owner_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied"
        )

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
    current_user: User = Depends(get_current_user),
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
    current_user: User = Depends(get_current_user),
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

    return [{
        "id": str(f.id),
        "name": f.name,
        "folderId": str(f.folder_id) if f.folder_id else None,
        "mimeType": f.name.rsplit(".", 1)[-1] if "." in f.name else "unknown",
        "uploadedBy": str(f.uploader_id),
        "createdAt": str(f.created_at),
    } for f in files]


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
