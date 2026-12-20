"""Mention inbox — the current user's @mentions across every surface (atlas #154).

Mounted at ``{API_V1_STR}/me/mentions``. Reads the ``mentions`` table (written by
``services.mentions`` on comment/body save), resolves each to a title + deep-link,
and exposes read-state management. Strictly self-scoped: a user only ever sees their
own mentions.
"""

from typing import Optional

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


# ── Threaded conversation + inline reply (atlas: a proper threaded inbox) ─────────────────────────
# A comment mention expands to its CONVERSATION in place — the whole comment thread (doc comments are
# threaded via parent_comment_id; issue comments are a flat per-issue list) — and you can reply from
# the inbox. All the doc/issue + workspace/repo routing is resolved server-side so the client stays
# thin. Scoped to the current user's own mentions.

def _mine_or_404(db: Session, user: User, mention_id: str):
    from ..models.mention import Mention
    m = (db.query(Mention)
         .filter(Mention.id == mention_id, Mention.mentioned_user_id == user.id).first())
    if m is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mention not found")
    return m


def _ser_comment(c, user_id) -> dict:
    author = getattr(c, "author", None)
    parent = getattr(c, "parent_comment_id", None)   # doc comments nest; issue comments have none
    return {
        "id": str(c.id),
        "parent_id": str(parent) if parent else None,
        "body": c.body,
        "author_username": author.username if author else None,
        "author_avatar_url": getattr(author, "avatar_url", None) if author else None,
        "created_at": str(c.created_at) if c.created_at else None,
        "is_me": str(c.author_id) == str(user_id),
    }


def _doc_comment_thread(db: Session, comment):
    """The whole doc-comment thread ``comment`` belongs to: its root (walk parent_comment_id) + every
    comment sharing that root, oldest-first. Returns (root_comment, [comments])."""
    from ..models.document import DocumentComment
    all_c = (db.query(DocumentComment)
             .filter(DocumentComment.document_id == comment.document_id,
                     DocumentComment.pending.is_(False))   # other people's unsent review drafts stay private
             .order_by(DocumentComment.created_at).all())
    by_id = {str(x.id): x for x in all_c}

    def root_of(x):
        seen = set()
        while x.parent_comment_id and str(x.parent_comment_id) in by_id and str(x.id) not in seen:
            seen.add(str(x.id))
            x = by_id[str(x.parent_comment_id)]
        return x

    root = root_of(comment)
    thread = [x for x in all_c if root_of(x).id == root.id]
    return root, thread


@router.get("/{mention_id}/thread")
async def mention_thread(
    mention_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """The comment conversation a mention belongs to, for inline threading in the inbox. Empty for
    non-comment mentions (issue/spec body, doc share, chat ask) — those just deep-link."""
    m = _mine_or_404(db, current_user, mention_id)
    if m.source_type == "doc_comment":
        from ..models.document import DocumentComment
        c = db.query(DocumentComment).filter(DocumentComment.id == m.source_id).first()
        if c is None:
            return {"kind": None, "comments": [], "can_reply": False}
        _root, thread = _doc_comment_thread(db, c)
        return {"kind": "doc_comment", "can_reply": True,
                "comments": [_ser_comment(x, current_user.id) for x in thread]}
    if m.source_type == "issue_comment":
        from ..models.issue import Comment
        c = db.query(Comment).filter(Comment.id == m.source_id).first()
        if c is None:
            return {"kind": None, "comments": [], "can_reply": False}
        thread = (db.query(Comment).filter(Comment.issue_id == c.issue_id)
                  .order_by(Comment.created_at).all())
        return {"kind": "issue_comment", "can_reply": True,
                "comments": [_ser_comment(x, current_user.id) for x in thread]}
    return {"kind": None, "comments": [], "can_reply": False}


class ReplyRequest(BaseModel):
    body: str = ""
    # The specific comment being replied to (Reddit-style nesting). None → reply at the thread root.
    parent_id: Optional[str] = None


@router.post("/{mention_id}/reply")
async def mention_reply(
    mention_id: str,
    body: ReplyRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Reply to the mention's comment thread from the inbox — a threaded reply on a doc comment, or a
    new comment on the issue. Marks the mention read."""
    m = _mine_or_404(db, current_user, mention_id)
    text = (body.body or "").strip()
    if not text:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Reply cannot be empty")

    if m.source_type == "doc_comment":
        from ..models.document import DocumentComment
        c = db.query(DocumentComment).filter(DocumentComment.id == m.source_id).first()
        if c is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Comment not found")
        root, _thread = _doc_comment_thread(db, c)
        # Reddit-style: reply under the SPECIFIC comment when given (validated same-document), else the
        # thread root.
        parent_id = (body.parent_id or "").strip() or None
        parent = root.id
        if parent_id:
            tgt = db.query(DocumentComment).filter(
                DocumentComment.id == parent_id, DocumentComment.document_id == c.document_id).first()
            if tgt is not None:
                parent = tgt.id
        reply = DocumentComment(document_id=c.document_id, author_id=current_user.id,
                                body=text, parent_comment_id=parent)
        db.add(reply)
        db.commit()
        db.refresh(reply)
        try:  # notify anyone @mentioned in the reply (best-effort, workspace-scoped)
            from ..models.document import Document
            doc = db.query(Document).filter(Document.id == c.document_id).first()
            if doc is not None and getattr(doc, "workspace_id", None):
                mentions.sync_workspace_mentions_safe(
                    db, source_type="doc_comment", source_id=reply.id, text=text,
                    author_id=current_user.id, workspace_id=doc.workspace_id)
        except Exception:  # pragma: no cover
            pass
    elif m.source_type == "issue_comment":
        from ..models.issue import Comment
        c = db.query(Comment).filter(Comment.id == m.source_id).first()
        if c is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Comment not found")
        reply = Comment(issue_id=c.issue_id, author_id=current_user.id, body=text)
        db.add(reply)
        db.commit()
        db.refresh(reply)
    else:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="This mention isn't a comment you can reply to")

    mentions.mark_read(db, current_user.id, str(m.id))  # replying implies you've seen it
    return _ser_comment(reply, current_user.id)
