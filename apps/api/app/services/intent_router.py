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

_CONF_MIN = 0.6

# The spec-assistant intent menu ({name: description}) for the standalone /assistant router. Other
# surfaces (e.g. the Builder's /studio/intent) pass their OWN menu to `classify` — one classifier,
# per-surface vocab (atlas #495).
_SPEC_INTENTS = {
    "spec_edit": "change or refine the specification (add/fix/extend requirements, sections, scope)",
    "qa": "answer a question about the spec or the codebase; requests no change",
    "plan": "break the spec into an epic + issues/stories (decompose, 'plan issues')",
    "clarify": "genuinely ambiguous between the above",
}


def _last_user(messages: list) -> str:
    for m in reversed(messages or []):
        if m.get("role") == "user" and (m.get("content") or "").strip():
            return m["content"].strip()
    return (messages[-1].get("content") if messages else "") or ""


def classify(prompt: str, *, model, api_key, intents: Optional[dict] = None,
             context: str = "", fallback: Optional[str] = None, system: Optional[str] = None) -> dict:
    """Generic single-label intent classifier shared across surfaces (atlas #495).

    ``intents`` = ``{name: description}`` (defaults to the spec-assistant menu); returns
    ``{intent, confidence}`` with ``intent`` always one of ``intents``. ``fallback`` (default: the
    first key) is returned when the model is unavailable / non-committal — classification never
    raises into the turn. ``system`` overrides the classifier's editable INSTRUCTION (e.g. from the
    prompt registry); the intent listing + JSON output contract are always appended in code."""
    from .llm import call_llm
    menu = intents or _SPEC_INTENTS
    keys = list(menu.keys())
    fb = fallback if fallback in menu else keys[0]
    if not prompt or not api_key:
        return {"intent": fb, "confidence": 0.0}
    listing = "\n".join(f"- {k}: {v}" for k, v in menu.items())
    instruction = (system or "You classify a user's message into EXACTLY ONE intent.").rstrip()
    system = (instruction + ' Output ONLY compact JSON '
              '{"intent": "<one of the listed keys>", "confidence": <0..1>}.\nIntents:\n' + listing)
    try:
        raw = call_llm(system, f"Context: {context}\n\nMessage: {prompt}", model=model, api_key=api_key) or ""
        s = raw[raw.find("{"): raw.rfind("}") + 1]
        data = json.loads(s)
        intent = data.get("intent") if data.get("intent") in menu else fb
        return {"intent": intent, "confidence": float(data.get("confidence", 0.5))}
    except Exception:  # never let classification break the turn
        return {"intent": fb, "confidence": 0.5}


def route(db: Session, document: Document, messages: list, refs=None) -> dict:
    """Classify the latest user message + dispatch. Returns a unified ``{intent, reply, …}`` the
    Builder renders (spec_edit/qa carry the {reply, proposed_content} chat contract; plan carries an
    ``action`` the client acts on; clarify carries MCQ ``options``)."""
    from . import spec_agent, spec_chat

    # Agent-native routing (atlas #495): let the VM agent self-route (edit / plan / answer) via its
    # tools — the model identifies intent natively, no upstream classifier. Falls back to the
    # classifier below when the VM path is disabled / repo-less / errors.
    try:
        native = spec_chat.agent_turn(db, document, messages, refs=refs)
    except Exception:
        native = None
    if native is not None:
        return native

    # ── Classifier fallback ─────────────────────────────────────────────────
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

    cls = (classify(prompt, model=creds.model, api_key=creds.api_key, context=ctx, fallback="qa")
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
