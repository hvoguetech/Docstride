"""ChatSession helpers (atlas #527).

Keeps the unification invariant: every spec conversation is backed by exactly one ChatSession
(``document_id`` set). ``get_or_create_for_document`` is called wherever a message is written to
a doc's thread, so new messages always carry ``session_id`` even when they come in through the
older ``/documents/{id}/session/*`` endpoints.
"""

from sqlalchemy.orm import Session

from ..models.chat_session import ChatSession


def get_or_create_for_document(db: Session, document) -> ChatSession:
    """The ChatSession bound to this document, creating it if missing. Caller commits."""
    session = (
        db.query(ChatSession)
        .filter(ChatSession.document_id == document.id)
        .order_by(ChatSession.created_at.asc())
        .first()
    )
    if session is not None:
        return session
    session = ChatSession(
        workspace_id=getattr(document, "workspace_id", None),
        repository_id=getattr(document, "repository_id", None),
        document_id=document.id,
        title=(document.title or "Untitled")[:200],
        created_by_id=getattr(document, "author_id", None),
    )
    db.add(session)
    db.flush()
    return session
