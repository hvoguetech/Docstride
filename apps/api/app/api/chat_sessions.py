"""First-class chat sessions (atlas #527).

Workspace-scoped conversations that may or may not be about a spec. A session can be created
empty, chatted into, listed among "past sessions", and later promoted to a spec (Phase 2). The
message store is unified: turns key on ``session_id`` (a spec's own thread is just the session
whose ``document_id`` is set).
"""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..core.access import ensure_workspace_full_access  # noqa: F401 (kept for parity/future)
from ..middleware.auth import get_current_user
from ..models.user import User
from ..models.workspace import Workspace
from ..models.repository import Repository
from ..models.chat_session import ChatSession
from ..models.session_message import SessionMessage, SESSION_MESSAGE_ROLES
from ..services import run_stream
from .workspace_scoped import get_workspace_or_404

router = APIRouter()


class ChatSessionCreate(BaseModel):
    title: Optional[str] = None
    repository_id: Optional[str] = None  # optional project grounding


class ChatMessageIn(BaseModel):
    role: str = "user"
    content: str = ""
    meta: Optional[dict] = None


def _topic(session_id) -> str:
    return f"chatsession:{session_id}"


def _session_dict(s: ChatSession, last: Optional[SessionMessage] = None, count: Optional[int] = None) -> dict:
    return {
        "id": str(s.id),
        "workspace_id": str(s.workspace_id) if s.workspace_id else None,
        "repository_id": str(s.repository_id) if s.repository_id else None,
        "document_id": str(s.document_id) if s.document_id else None,
        "title": s.title,
        "created_by_id": str(s.created_by_id) if s.created_by_id else None,
        "created_at": s.created_at.isoformat() if s.created_at else None,
        "updated_at": s.updated_at.isoformat() if s.updated_at else None,
        "last_message": (last.content or "")[:160] if last is not None else None,
        "message_count": count,
    }


def _msg_dict(m: SessionMessage, author_name: Optional[str]) -> dict:
    return {
        "id": str(m.id),
        "session_id": str(m.session_id) if m.session_id else None,
        "document_id": str(m.document_id) if m.document_id else None,
        "author_id": str(m.author_id) if m.author_id else None,
        "author_username": author_name,
        "role": m.role,
        "content": m.content or "",
        "meta": m.meta or {},
        "created_at": m.created_at.isoformat() if m.created_at else None,
    }


def _session_or_404(session_id: str, db: Session, current_user: User) -> ChatSession:
    """Load a session and verify access: its creator always, otherwise a workspace member."""
    s = db.query(ChatSession).filter(ChatSession.id == session_id).first()
    if not s:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chat session not found")
    if s.created_by_id == current_user.id:
        return s
    if s.workspace_id and s.workspace is not None:
        get_workspace_or_404(s.workspace.slug, db, current_user)  # raises 403/404 if no access
        return s
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")


@router.post("/workspaces/{slug}/chat-sessions", status_code=status.HTTP_201_CREATED)
async def create_chat_session(
    slug: str,
    data: ChatSessionCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Start a new, empty conversation in a workspace. Optionally ground it in a project."""
    workspace = get_workspace_or_404(slug, db, current_user)
    repository_id = None
    if data.repository_id:
        repo = db.query(Repository).filter(
            Repository.id == data.repository_id, Repository.workspace_id == workspace.id
        ).first()
        if not repo:
            raise HTTPException(status_code=404, detail="Project not found in this workspace")
        repository_id = repo.id
    s = ChatSession(
        workspace_id=workspace.id,
        repository_id=repository_id,
        title=(data.title or None),
        created_by_id=current_user.id,
    )
    db.add(s)
    db.commit()
    db.refresh(s)
    return _session_dict(s)


@router.get("/workspaces/{slug}/chat-sessions")
async def list_chat_sessions(
    slug: str,
    limit: int = Query(50, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Past sessions in this workspace, most-recently-active first, each with a short preview."""
    workspace = get_workspace_or_404(slug, db, current_user)
    sessions = (
        db.query(ChatSession)
        .filter(ChatSession.workspace_id == workspace.id)
        .order_by(ChatSession.updated_at.desc())
        .limit(limit)
        .all()
    )
    out = []
    for s in sessions:
        last = (
            db.query(SessionMessage)
            .filter(SessionMessage.session_id == s.id)
            .order_by(SessionMessage.created_at.desc())
            .first()
        )
        count = db.query(SessionMessage).filter(SessionMessage.session_id == s.id).count()
        out.append(_session_dict(s, last=last, count=count))
    return {"sessions": out}


@router.get("/chat-sessions/{session_id}")
async def get_chat_session(
    session_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    s = _session_or_404(session_id, db, current_user)
    return _session_dict(s)


@router.get("/chat-sessions/{session_id}/messages")
async def list_chat_messages(
    session_id: str,
    limit: int = Query(300, le=1000),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    s = _session_or_404(session_id, db, current_user)
    rows = (
        db.query(SessionMessage)
        .filter(SessionMessage.session_id == s.id)
        .order_by(SessionMessage.created_at.asc())
        .limit(limit)
        .all()
    )
    ids = {r.author_id for r in rows if r.author_id}
    names = {u.id: u.username for u in (db.query(User).filter(User.id.in_(ids)).all() if ids else [])}
    return {"messages": [_msg_dict(m, names.get(m.author_id)) for m in rows]}


@router.post("/chat-sessions/{session_id}/messages", status_code=status.HTTP_201_CREATED)
async def post_chat_message(
    session_id: str,
    data: ChatMessageIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Append a turn and fan it out live to participants on topic ``chatsession:{id}``."""
    s = _session_or_404(session_id, db, current_user)
    role = data.role if data.role in SESSION_MESSAGE_ROLES else "user"
    content = (data.content or "").strip()
    if not content and not (data.meta or {}):
        raise HTTPException(status_code=422, detail="Empty message")

    msg = SessionMessage(
        session_id=s.id,
        document_id=s.document_id,  # keeps the spec's own thread in sync once promoted
        author_id=current_user.id,
        role=role,
        content=content,
        meta=data.meta or None,
    )
    db.add(msg)
    # First user turn names an untitled session, so "past sessions" reads sensibly.
    if not s.title and role == "user" and content:
        s.title = content[:80]
    from sqlalchemy import func as _func
    s.updated_at = _func.now()
    db.commit()
    db.refresh(msg)

    payload = _msg_dict(msg, current_user.username)
    try:  # best-effort live fan-out; the stored row is the source of truth for replay
        run_stream.publish(_topic(s.id), {"type": "session_message", "message": payload},
                           repo_id=s.repository_id)
    except Exception:  # pragma: no cover
        pass
    return payload
