"""Intent router (atlas #495, P1) — one prompt → classify → dispatch to the engine that owns it.

Deterministic classify-then-switch (NOT an agent-with-all-the-tools deciding freely), so routing is
predictable + auditable. P1 intents are all doc-scoped and READ/PROPOSE-ONLY:

  * spec_edit — change/refine the spec  → spec_chat.reply (VM, grounded) → proposed revision
  * qa        — answer about spec/repo  → spec_agent.chat
  * plan      — decompose into issues   → tell the client to open the planner (human Create)
  * clarify   — ambiguous               → ask (MCQ), then re-route

The router NEVER mutates — every write stays behind its engine's existing gate. code / tracker /
memory intents arrive in later phases (design: docs/spec-intent-router-plan.md).
"""
from __future__ import annotations

import json
import logging
from typing import Optional

from sqlalchemy.orm import Session

from ..models.document import Document
from ..models.repository import Repository
from . import ai_stage_resolver

logger = logging.getLogger(__name__)

_INTENTS = ("spec_edit", "qa", "plan", "clarify")
_CONF_MIN = 0.6

_CLASSIFY_SYSTEM = (
    "You classify a user's message to a spec/dev assistant into ONE intent. "
    'Output ONLY compact JSON: {"intent": "spec_edit|qa|plan|clarify", "confidence": <0..1>}. '
    "spec_edit = change or refine the specification. qa = answer a question about the spec or the "
    "codebase. plan = break the spec into an epic + issues/stories. clarify = genuinely ambiguous "
    "between these. When torn between qa and spec_edit, prefer qa; use clarify only when truly unsure."
)


def _last_user(messages: list) -> str:
    for m in reversed(messages or []):
        if m.get("role") == "user" and (m.get("content") or "").strip():
            return m["content"].strip()
    return (messages[-1].get("content") if messages else "") or ""


def classify(prompt: str, *, model, api_key, context: str = "") -> dict:
    """Cheap structured classification. Safest fallback on any failure = ``qa`` (just answer)."""
    from .llm import call_llm
    if not prompt:
        return {"intent": "qa", "confidence": 0.0}
    try:
        raw = call_llm(_CLASSIFY_SYSTEM, f"Context: {context}\n\nMessage: {prompt}",
                       model=model, api_key=api_key) or ""
        s = raw[raw.find("{"): raw.rfind("}") + 1]
        data = json.loads(s)
        intent = data.get("intent") if data.get("intent") in _INTENTS else "qa"
        return {"intent": intent, "confidence": float(data.get("confidence", 0.5))}
    except Exception:  # never let classification break the turn
        return {"intent": "qa", "confidence": 0.5}


def route(db: Session, document: Document, messages: list, refs=None) -> dict:
    """Classify the latest user message + dispatch. Returns a unified ``{intent, reply, …}`` the
    Builder renders (spec_edit/qa carry the {reply, proposed_content} chat contract; plan carries an
    ``action`` the client acts on; clarify carries MCQ ``options``)."""
    from . import spec_agent, spec_chat

    prompt = _last_user(messages)
    repository = (
        db.query(Repository).filter(Repository.id == document.repository_id).first()
        if document.repository_id else None
    )
    creds = (
        ai_stage_resolver.effective_creds_for_repository(db, repository, "spec_writer")
        if repository is not None
        else ai_stage_resolver.effective_creds(db, document.workspace_id, "spec_writer")
    )
    ctx = f"spec '{document.title}'"
    if repository is not None and getattr(repository, "full_name", None):
        ctx += f" in repo {repository.full_name}"

    cls = (classify(prompt, model=creds.model, api_key=creds.api_key, context=ctx)
           if creds.api_key else {"intent": "qa", "confidence": 0.5})
    intent, conf = cls["intent"], cls["confidence"]

    if intent == "clarify" or conf < _CONF_MIN:
        return {
            "intent": "clarify",
            "reply": "I can take that a few ways — which did you mean?",
            "options": ["Edit the spec", "Answer a question about it", "Break it into issues"],
            "enabled": True,
        }
    if intent == "plan":
        return {
            "intent": "plan",
            "reply": "Let's break this into an epic + issues — opening the planner.",
            "action": "open_plan",
            "enabled": True,
        }
    if intent == "spec_edit":
        r = None
        try:
            r = spec_chat.reply(db, document, messages, refs=refs)  # grounded VM path when enabled
        except Exception:
            r = None
        r = r or spec_agent.chat(db, document, messages, refs=refs)  # fallback / not-enabled
        return {"intent": "spec_edit", **r}

    # qa (default)
    return {"intent": "qa", **spec_agent.chat(db, document, messages, refs=refs)}
