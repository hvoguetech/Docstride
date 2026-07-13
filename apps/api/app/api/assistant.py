"""In-app Assistant API (atlas #253) — context-aware, read-only Q&A across repo tabs.

Mounted at /repos/{owner}/{repo}/assistant. One endpoint, POST /chat, backing the shared
Assistant pane in the web workspace shell. Agents may call it too (X-API-Key) — it's read-only.
"""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..core.access import ensure_repo_access
from ..middleware.auth import get_current_user_or_api_key
from ..models.user import User
from ..models.repository import Repository

router = APIRouter()


class AssistantMessage(BaseModel):
    role: str
    content: str


class AssistantContext(BaseModel):
    kind: Optional[str] = None       # issue | run | note | <tab> | overview
    ref: Optional[str] = None        # e.g. "#42" for an issue
    id: Optional[str] = None         # entity id for run/note
    label: Optional[str] = None


class AssistantRef(BaseModel):
    kind: str                        # 'doc' (spec) | 'issue'
    id: Optional[str] = None         # document id for kind='doc'
    ref: Optional[str] = None        # '#N' for kind='issue'


class AssistantChatRequest(BaseModel):
    messages: list[AssistantMessage]
    context: Optional[AssistantContext] = None
    refs: Optional[list[AssistantRef]] = None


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


@router.post("/chat")
async def assistant_chat(
    owner: str,
    repo: str,
    body: AssistantChatRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """One conversational turn for the in-app assistant, grounded in the current view.
    Returns {reply, enabled, context_label}. Read-only — generates a reply only, never mutates."""
    from ..services import assistant
    repository = _get_repo(owner, repo, db, current_user)
    return assistant.chat(
        db, repository, owner, repo,
        body.context.model_dump() if body.context else {},
        [m.model_dump() for m in body.messages],
        refs=[r.model_dump() for r in body.refs] if body.refs else None,
    )
