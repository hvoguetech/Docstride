"""Agentic spec chat reply (atlas #481, P3) — route a spec conversation turn through the VM agent.

When ``SPEC_WRITER_SDK_ENABLED`` and the doc is repo-bound, produce the ``/agent/chat`` reply from
the grounded Freestyle VM agent — resuming the document's session in its warm VM (atlas #480) so
follow-ups continue the same conversation — instead of the ungrounded ``spec_agent.chat``. Returns
the SAME ``{reply, proposed_content, enabled, resolved_refs}`` contract (so the Builder chat is
unchanged), or ``None`` to signal the caller to fall back to ``spec_agent.chat``.

Governance holds: the agent PROPOSES (``proposed_content`` = a proposed revision via ``emit_spec``);
a human applies it through the normal revision save. No writes from the VM.
"""
from __future__ import annotations

import logging
from typing import Optional

from sqlalchemy.orm import Session

from ..models.document import Document
from ..models.repository import Repository
from ..models.spec_chat_session import SpecChatSession
from . import spec_writer_sdk, ai_stage_resolver

logger = logging.getLogger(__name__)


def _latest_user_prompt(messages: list) -> str:
    for m in reversed(messages or []):
        if m.get("role") == "user" and (m.get("content") or "").strip():
            return m["content"].strip()
    return (messages[-1].get("content") if messages else "") or ""


def reply(db: Session, document: Document, messages: list, refs=None) -> Optional[dict]:
    """One grounded chat turn in the doc's warm VM, or ``None`` to fall back to spec_agent.chat."""
    if not spec_writer_sdk.is_enabled():
        return None
    repository = (
        db.query(Repository).filter(Repository.id == document.repository_id).first()
        if document.repository_id else None
    )
    if repository is None or not getattr(repository, "github_url", None):
        return None
    creds = ai_stage_resolver.effective_creds_for_repository(db, repository, "spec_writer")
    if not creds.api_key:
        return None

    prompt = _latest_user_prompt(messages)
    if not prompt:
        return None

    # Resume the doc's warm session (VM + SDK session) if we have one.
    sess = db.query(SpecChatSession).filter(SpecChatSession.document_id == document.id).first()

    git_token = None
    try:
        from . import github_install
        wt = github_install.workspace_token(db, repository.workspace_id)
        git_token = wt[0] if wt else None
    except Exception:  # optional — public repos clone without it
        git_token = None

    result = spec_writer_sdk.run_spec_writer_sdk(
        db, repository, document,
        user_prompt=prompt,
        workspace_id=repository.workspace_id,
        run_token="",  # TODO(#479): run-scoped atlas MCP token — repo tools work without it
        anthropic_api_key=creds.api_key,
        model=creds.model,
        repo_url=repository.github_url,
        git_token=git_token,
        reuse_vm_id=(sess.vm_id if sess else None),
        session_id=(sess.sdk_session_id if sess else None),
        keep_warm=True,  # keep the VM warm for the next turn (interactive chat)
    )
    if not result or not result.get("ok"):
        # No usable turn (e.g. a pure Q&A turn produced no emit_spec) → let spec_agent.chat handle it.
        return None

    # Persist the warm pointers so the next turn resumes this VM + session.
    try:
        vm_id, new_sid = result.get("vm_id"), result.get("session_id")
        if sess is None:
            db.add(SpecChatSession(document_id=document.id, vm_id=vm_id, sdk_session_id=new_sid))
        else:
            sess.vm_id = vm_id or sess.vm_id
            sess.sdk_session_id = new_sid or sess.sdk_session_id
        db.commit()
    except Exception:  # pragma: no cover — a cache write must not fail the turn
        db.rollback()

    frames = result.get("frames") or []
    reply_text = "\n".join(
        f.get("text", "") for f in frames if isinstance(f, dict) and f.get("type") == "text"
    ).strip()
    proposed = result.get("spec") or None
    if not reply_text:
        reply_text = "Proposed an updated spec — review the diff." if proposed else "Done."
    return {"reply": reply_text, "proposed_content": proposed, "enabled": True, "resolved_refs": []}
