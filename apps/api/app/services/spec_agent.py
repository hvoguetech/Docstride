"""Refinery Agent — conversational spec assistant (Spec Workspace Phase 3).

Reads the current spec + the conversation and replies. When the user asks to change the
spec, the model returns the FULL revised spec inside a ```proposed-spec fenced block; we
split that out as `proposed_content` so the UI can show a diff and let a HUMAN apply it
(propose → human applies → new revision). The agent never writes the doc itself —
accountability stays with the human (it just proposes).

Reuses the per-workspace Anthropic key + the prompt registry, like the other spec stages.
"""

from __future__ import annotations

import logging
import re
from typing import Optional

from sqlalchemy.orm import Session

from ..core.config import settings
from ..models.document import Document, DocumentRevision
from ..models.repository import Repository
from . import prompt_registry, workspace_llm
from .llm import call_llm

logger = logging.getLogger(__name__)

PROMPT_KEY = "spec.agent"
_BLOCK_RE = re.compile(r"```proposed-spec\s*\n(.*?)\n```", re.DOTALL)


def _split_proposal(raw: str) -> tuple[str, Optional[str]]:
    """Pull the ```proposed-spec block out; return (reply_without_block, proposed_or_None)."""
    m = _BLOCK_RE.search(raw or "")
    if not m:
        return (raw or "").strip(), None
    proposed = m.group(1).strip()
    reply = (raw[: m.start()] + raw[m.end():]).strip()
    return (reply or "I've drafted a revised version — review the proposed changes."), proposed


def chat(db: Session, document: Document, messages: list[dict], model: Optional[str] = None) -> dict:
    """Run one turn. messages = [{role:'user'|'assistant', content}], newest last.
    Returns {reply, proposed_content, enabled}."""
    revision = (
        db.query(DocumentRevision)
        .filter(DocumentRevision.id == document.current_revision_id)
        .first()
    )
    content = (revision.content_text if revision else "") or ""
    repository = db.query(Repository).filter(Repository.id == document.repository_id).first()
    creds = workspace_llm.resolve_for_repository(db, repository)
    if not creds.api_key:
        return {
            "reply": "The AI assistant isn't configured for this workspace yet — set an "
                     "Anthropic API key in workspace settings to enable it.",
            "proposed_content": None,
            "enabled": False,
        }

    resolved = prompt_registry.resolve(db, PROMPT_KEY, repository)
    transcript = "\n\n".join(f"{m.get('role', 'user').upper()}: {m.get('content', '')}" for m in messages)
    user = (
        f"You are helping refine the spec titled \"{document.title}\".\n\n"
        f"Current spec content:\n\"\"\"\n{content}\n\"\"\"\n\n"
        f"Conversation so far (reply to the latest USER turn):\n{transcript}\n\n"
        f"If the user is asking to change/improve/rewrite the spec, return the FULL revised "
        f"spec markdown inside a fenced block exactly like:\n```proposed-spec\n<entire new spec>\n```\n"
        f"Otherwise just answer conversationally with no fenced block."
    )
    pre = (resolved.preamble or "").strip()
    raw = call_llm(resolved.system, f"{pre}\n\n{user}" if pre else user,
                   model=model or creds.model, api_key=creds.api_key)
    if raw is None:
        return {"reply": "(no response from the model)", "proposed_content": None, "enabled": True}
    reply, proposed = _split_proposal(raw)
    return {"reply": reply, "proposed_content": proposed, "enabled": True}
