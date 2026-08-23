"""Mention inbox — the current user's @mentions across every surface (atlas #154).

Mounted at ``{API_V1_STR}/me/mentions``. Reads the ``mentions`` table (written by
``services.mentions`` on comment/body save), resolves each to a title + deep-link,
and exposes read-state management. Strictly self-scoped: a user only ever sees their
own mentions.
"""

from pydantic import BaseModel
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..middleware.auth import get_current_user
from ..models.user import User
from ..services import mentions

router = APIRouter()


@router.get("")
async def list_inbox(
    unread_only: bool = False,
    limit: int = 200,
    offset: int = 0,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """The current user's mention inbox, THREADED by target entity (issue / doc / chat) — mirroring
    threaded comments — newest activity first, with a global unread count. ``items`` (flat) is kept
    for back-compat."""
    limit = max(1, min(limit, 300))
    items = mentions.inbox_items(
        db, current_user.id, unread_only=unread_only, limit=limit, offset=offset
    )
    return {
        "threads": mentions.inbox_threads(db, current_user.id, unread_only=unread_only, limit=limit),
        "items": [mentions.resolve_context(db, m) for m in items],
        "unread_count": mentions.unread_count(db, current_user.id),
    }


@router.get("/unread-count")
async def inbox_unread_count(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Just the unread count — cheap, for a nav badge / polling."""
    return {"count": mentions.unread_count(db, current_user.id)}


@router.post("/read-all")
async def inbox_mark_all_read(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Mark every unread mention for the current user as read."""
    n = mentions.mark_all_read(db, current_user.id)
    return {"marked_read": n}


class BulkReadRequest(BaseModel):
    ids: list[str] = []


@router.post("/read")
async def inbox_mark_read_bulk(
    body: BulkReadRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Mark a set of mentions read at once — powers thread-level 'mark read' (all a thread's mentions).
    Scoped to the current user; foreign/unknown ids are ignored."""
    n = mentions.mark_read_bulk(db, current_user.id, body.ids)
    return {"marked_read": n}


@router.post("/{mention_id}/read")
async def inbox_mark_read(
    mention_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Mark a single mention read. 404 if it isn't the current user's."""
    m = mentions.mark_read(db, current_user.id, mention_id)
    if m is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mention not found")
    return {"id": str(m.id), "is_read": m.is_read}
