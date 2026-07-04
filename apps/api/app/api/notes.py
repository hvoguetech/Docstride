"""Notes API — lightweight personal notes captured from a conversation (atlas #170).

Mounted at ``/repos/{owner}/{repo}/notes``. Personal by default (author-only read/write);
``is_shared`` exposes a note read-only to the workspace. Free-floating (optional issue/doc/pr
links). Notes never feed agent context — see epic #169 for the promote-to-document path.

Auth uses ``get_current_user_or_api_key`` so the same endpoints serve the web UI (JWT) and the
``create_note`` MCP tool (agent API key) from the Claude Code terminal.
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..core.access import ensure_repo_access
from ..middleware.auth import get_current_user_or_api_key
from ..models.user import User
from ..models.repository import Repository
from ..models.note import Note, NOTE_SOURCES
from ..schemas.note import NoteCreate, NoteUpdate

router = APIRouter()  # mounted at /repos/{owner}/{repo}/notes


def _get_repo(owner: str, repo: str, db: Session, user: User) -> Repository:
    repository = (
        db.query(Repository)
        .join(User, Repository.owner_id == User.id)
        .filter(User.username == owner, Repository.name == repo)
        .first()
    )
    if not repository:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")
    ensure_repo_access(repository, user, db)
    return repository


def _serialize(note: Note, current_user: User) -> dict:
    return {
        "id": str(note.id),
        "repository_id": str(note.repository_id),
        "workspace_id": str(note.workspace_id) if note.workspace_id else None,
        "author_id": str(note.author_id) if note.author_id else None,
        "author_username": note.author.username if note.author else None,
        "is_mine": note.author_id == current_user.id,
        "is_shared": note.is_shared,
        "title": note.title,
        "body": note.body,
        "tags": note.tags or [],
        "source": note.source,
        "issue_number": note.issue_number,
        "doc_id": str(note.doc_id) if note.doc_id else None,
        "pr_url": note.pr_url,
        "created_at": note.created_at.isoformat() if note.created_at else None,
        "updated_at": note.updated_at.isoformat() if note.updated_at else None,
    }


def _get_own_note(note_id: str, repository: Repository, db: Session, current_user: User) -> Note:
    """Fetch a note the current user is allowed to MUTATE (author-only). 404 if missing, 403 if not theirs."""
    note = (
        db.query(Note)
        .filter(Note.id == note_id, Note.repository_id == repository.id)
        .first()
    )
    if note is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Note not found")
    if note.author_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You can only modify your own notes")
    return note


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_note(
    owner: str,
    repo: str,
    payload: NoteCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Create a note owned by the current user. Personal unless ``is_shared`` is set."""
    repository = _get_repo(owner, repo, db, current_user)
    note = Note(
        repository_id=repository.id,
        workspace_id=repository.workspace_id,
        author_id=current_user.id,
        title=payload.title,
        body=payload.body,
        tags=payload.tags or [],
        is_shared=payload.is_shared,
        source=payload.source if payload.source in NOTE_SOURCES else None,
        issue_number=payload.issue_number,
        doc_id=payload.doc_id,
        pr_url=payload.pr_url,
    )
    db.add(note)
    db.commit()
    db.refresh(note)
    return _serialize(note, current_user)


@router.get("")
async def list_notes(
    owner: str,
    repo: str,
    q: str = "",
    tag: str = "",
    issue_number: int = 0,
    limit: int = 50,
    offset: int = 0,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """The current user's own notes plus workspace-shared ones, newest-first."""
    repository = _get_repo(owner, repo, db, current_user)
    limit = max(1, min(limit, 100))

    query = db.query(Note).filter(
        Note.repository_id == repository.id,
        or_(Note.author_id == current_user.id, Note.is_shared.is_(True)),
    )
    if q:
        like = f"%{q}%"
        query = query.filter(or_(Note.title.ilike(like), Note.body.ilike(like)))
    if issue_number:
        query = query.filter(Note.issue_number == issue_number)

    rows = query.order_by(Note.created_at.desc()).all()
    # Tag filter in Python for storage portability (JSON column). Fine at personal-note volume;
    # revisit with JSONB containment if notes ever grow large.
    if tag:
        rows = [n for n in rows if tag in (n.tags or [])]
    page = rows[offset:offset + limit]
    return {"items": [_serialize(n, current_user) for n in page], "total": len(rows)}


@router.get("/{note_id}")
async def get_note(
    owner: str,
    repo: str,
    note_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Read one note — visible if it's yours or shared to the workspace."""
    repository = _get_repo(owner, repo, db, current_user)
    note = (
        db.query(Note)
        .filter(Note.id == note_id, Note.repository_id == repository.id)
        .first()
    )
    if note is None or (note.author_id != current_user.id and not note.is_shared):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Note not found")
    return _serialize(note, current_user)


@router.patch("/{note_id}")
async def update_note(
    owner: str,
    repo: str,
    note_id: str,
    payload: NoteUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Update fields of your own note (only provided fields change)."""
    repository = _get_repo(owner, repo, db, current_user)
    note = _get_own_note(note_id, repository, db, current_user)
    data = payload.model_dump(exclude_unset=True)
    for field, value in data.items():
        setattr(note, field, value)
    db.commit()
    db.refresh(note)
    return _serialize(note, current_user)


@router.delete("/{note_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_note(
    owner: str,
    repo: str,
    note_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Delete your own note."""
    repository = _get_repo(owner, repo, db, current_user)
    note = _get_own_note(note_id, repository, db, current_user)
    db.delete(note)
    db.commit()


@router.post("/{note_id}/share")
async def share_note(
    owner: str,
    repo: str,
    note_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Share your note with the workspace (read-only for others)."""
    repository = _get_repo(owner, repo, db, current_user)
    note = _get_own_note(note_id, repository, db, current_user)
    note.is_shared = True
    db.commit()
    db.refresh(note)
    return _serialize(note, current_user)


@router.post("/{note_id}/unshare")
async def unshare_note(
    owner: str,
    repo: str,
    note_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Make your note private again."""
    repository = _get_repo(owner, repo, db, current_user)
    note = _get_own_note(note_id, repository, db, current_user)
    note.is_shared = False
    db.commit()
    db.refresh(note)
    return _serialize(note, current_user)
