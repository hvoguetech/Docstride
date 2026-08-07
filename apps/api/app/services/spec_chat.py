"""Grounded VM spec turns (atlas #481/#495) — the doc-scoped chat/agent engine.

Two entry points over one shared VM turn:
- ``reply()``     — a focused spec-EDIT turn; returns the ``{reply, proposed_content}`` chat contract
                    (used by the classifier's spec_edit dispatch).
- ``agent_turn()``— AGENT-NATIVE routing (#495): the VM agent self-routes — edit / plan / answer —
                    via which proposal tool it calls; returns a unified ``{intent, reply, …}``.

Both run the grounded Freestyle VM agent, resuming the document's warm session (#480). Governance
holds: the agent PROPOSES (``proposed_content`` = a revision via ``emit_spec``; ``plan`` = an epic +
stories via ``propose_plan``) and a human applies — the VM never mutates. Returns ``None`` to signal
the caller to fall back (to ``spec_agent.chat`` / the classifier).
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


def _reply_text(frames) -> str:
    return "\n".join(
        f.get("text", "") for f in (frames or []) if isinstance(f, dict) and f.get("type") == "text"
    ).strip()


def _vm_turn(db: Session, document: Document, messages: list, *, router: bool) -> Optional[dict]:
    """Shared plumbing for a grounded VM turn: resolve creds/repo/session, run the VM agent (router
    or focused-edit), persist the warm session pointers. Returns the raw run result, or ``None`` to
    fall back."""
    if not spec_writer_sdk.is_enabled():
        return None
    repository = (
        db.query(Repository).filter(Repository.id == document.repository_id).first()
        if document.repository_id else None
    )
    # The repos to scan: the owning project + any attached scan repos (atlas #501/#502) — so a
    # project-less spec, or a project spec with extra repos, grounds in the interactive chat too.
    sources = spec_writer_sdk.resolve_scan_sources(db, document, repository)
    if not sources:
        return None
    primary, extras = sources[0], sources[1:]
    # Creds: repo-scoped when the doc belongs to a project; else the doc's WORKSPACE key so a
    # project-less scan spec still resolves.
    creds = (ai_stage_resolver.effective_creds_for_repository(db, repository, "spec_writer")
             if repository is not None
             else ai_stage_resolver.effective_creds(db, document.workspace_id, "spec_writer"))
    if not creds.api_key:
        return None
    prompt = _latest_user_prompt(messages)
    if not prompt:
        return None

    sess = db.query(SpecChatSession).filter(SpecChatSession.document_id == document.id).first()

    result = spec_writer_sdk.run_spec_writer_sdk(
        db, repository, document,
        user_prompt=prompt,
        workspace_id=(primary.get("workspace_id")
                      or (repository.workspace_id if repository is not None else document.workspace_id)),
        run_token="",  # TODO(#479): run-scoped atlas MCP token — repo tools work without it
        anthropic_api_key=creds.api_key,
        model=creds.model,
        repo_url=primary["repo_url"],
        git_token=primary.get("git_token"),
        ref=primary.get("branch"),
        extra_repos=[{"repo_url": s["repo_url"], "git_token": s.get("git_token"),
                      "ref": s.get("branch"), "label": s.get("full_name")} for s in extras],
        reuse_vm_id=(sess.vm_id if sess else None),
        session_id=(sess.sdk_session_id if sess else None),
        keep_warm=True,  # keep the VM warm for the next turn (interactive chat)
        router=router,
    )
    if not result or not result.get("ok"):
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
    return result


def reply(db: Session, document: Document, messages: list, refs=None) -> Optional[dict]:
    """A focused, grounded spec-EDIT turn → the {reply, proposed_content} chat contract, or None."""
    result = _vm_turn(db, document, messages, router=False)
    if result is None:
        return None
    proposed = result.get("spec") or None
    reply_text = _reply_text(result.get("frames")) or (
        "Proposed an updated spec — review the diff." if proposed else "Done.")
    return {"reply": reply_text, "proposed_content": proposed, "enabled": True, "resolved_refs": []}


def agent_turn(db: Session, document: Document, messages: list, refs=None) -> Optional[dict]:
    """Agent-native routing (atlas #495): the VM agent self-routes (edit / plan / answer) via its
    tools. Maps the result to a unified reply — ``proposed_content`` (a spec revision), ``plan`` (an
    epic + stories to open the planner with), or a plain answer — or ``None`` to fall back to the
    classifier. The agent decides intent; governance is the propose-only toolset + human apply."""
    result = _vm_turn(db, document, messages, router=True)
    if result is None:
        return None
    reply_text = _reply_text(result.get("frames"))
    plan = result.get("plan") or None
    spec = result.get("spec") or None
    if plan:
        return {"intent": "plan", "reply": reply_text or "Proposed a plan to break this into issues.",
                "plan": plan, "action": "open_plan", "enabled": True}
    if spec:
        return {"intent": "spec_edit", "reply": reply_text or "Proposed a spec update — review the diff.",
                "proposed_content": spec, "enabled": True}
    return {"intent": "qa", "reply": reply_text or "…", "enabled": True}
