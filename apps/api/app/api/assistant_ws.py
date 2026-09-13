"""Workspace-level in-app Assistant API (pivot) — the app-shell's global "ask anything" Q&A.

Mirrors the repo assistant (:mod:`assistant`, mounted under /repos/{owner}/{repo}/assistant)
but grounds on the WHOLE workspace, so the shell's top-bar Ask panel answers across a company's
products, specs, and docs. Mounted at /workspaces/{slug}/assistant. One endpoint, POST /chat.
Read-only.
"""

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..middleware.auth import get_current_user
from ..models.user import User
from .workspace_scoped import get_workspace_or_404

router = APIRouter()


class AssistantMessage(BaseModel):
    role: str
    content: str


class WsAssistantChatRequest(BaseModel):
    messages: list[AssistantMessage]


@router.post("/chat")
async def workspace_assistant_chat(
    slug: str,
    body: WsAssistantChatRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """One conversational turn for the workspace-level assistant, grounded in the workspace.
    Returns {reply, enabled, context_label}. Read-only — generates a reply only, never mutates."""
    from ..services import assistant_ws
    workspace = get_workspace_or_404(slug, db, current_user)
    return assistant_ws.chat(db, workspace, [m.model_dump() for m in body.messages])
