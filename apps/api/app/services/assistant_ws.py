"""Workspace-level in-app Assistant — the shell's global "ask anything" Q&A (pivot).

Mirrors the repo assistant (:mod:`assistant`) but grounds on the WHOLE workspace (company)
instead of one repo/tab, so the app-shell's top-bar Ask panel can answer questions across a
company's products, specs, and documentation. Reuses the per-workspace Anthropic key +
``call_llm`` (same seam as the Spec Agent). Read-only by design: it explains and suggests, it
never mutates and never claims to have acted — actions stay with the human.
"""

from __future__ import annotations

import logging
from typing import Optional

from sqlalchemy.orm import Session

from ..models.workspace import Workspace
from . import ai_stage_resolver
from .llm import call_llm

logger = logging.getLogger(__name__)

_MAX_CTX = 6000  # budget for the assembled context block

SYSTEM = (
    "You are the in-app assistant for an AI-native SDLC + documentation platform. You help the "
    "user with questions about their company workspace — its products/teams, specifications, and "
    "documentation — and with general product and software questions. Answer concisely and "
    "helpfully. Prefer the grounded workspace context below; when it does not contain the answer "
    "you may still help from general knowledge, but say plainly when you are going beyond the "
    "workspace's own data rather than inventing specifics about it. You are READ-ONLY: you may "
    "explain, summarize, and suggest next steps, but you never take actions or claim to have "
    "changed anything — the human acts."
)


def _assemble_context(db: Session, workspace: Workspace) -> tuple[str, str]:
    """Build a light, best-effort grounding block for the whole workspace + a display label.
    Each grounding source is independent and degrades to nothing on error — never raises."""
    label = workspace.name or workspace.slug or "Workspace"
    parts = [f"Company workspace: {workspace.name} (slug: {workspace.slug})."]

    # Products / teams (optional per the pivot — a workspace can be documentation-only).
    try:
        from ..models.product import Product
        prods = db.query(Product.name).filter(Product.workspace_id == workspace.id).all()
        names = [p[0] for p in prods if p and p[0]]
        if names:
            parts.append(f"Products/teams in this workspace ({len(names)}): {', '.join(names[:40])}.")
        else:
            parts.append("This workspace has no products yet (it is documentation-only).")
    except Exception as e:  # pragma: no cover — grounding is best-effort, never fatal
        logger.debug("assistant_ws product grounding skipped: %s", e)

    # Documents & specs (titles only — enough for "what do we have / is there a spec for X").
    try:
        from ..models.document import Document
        rows = (
            db.query(Document.title)
            .filter(Document.workspace_id == workspace.id)
            .order_by(Document.updated_at.desc())
            .limit(60)
            .all()
        )
        titles = [r[0] for r in rows if r and r[0]]
        if titles:
            parts.append(
                f"Documents & specs in this workspace (showing {len(titles)} most-recent): "
                + "; ".join(titles[:50])
                + "."
            )
    except Exception as e:  # pragma: no cover — grounding is best-effort, never fatal
        logger.debug("assistant_ws document grounding skipped: %s", e)

    return "\n".join(parts)[:_MAX_CTX], label


def chat(db: Session, workspace: Workspace, messages: list[dict],
         model: Optional[str] = None) -> dict:
    """One conversational turn for the workspace-level assistant. ``messages`` = [{role, content}],
    newest last. Returns {reply, enabled, context_label} (shape parity with the repo assistant)."""
    ctx_text, label = _assemble_context(db, workspace)

    creds = ai_stage_resolver.effective_creds(db, workspace.id, "assistant")
    if not creds.api_key:
        return {
            "reply": "The assistant isn't configured for this workspace yet — add an Anthropic "
                     "API key in Settings → AI to enable it.",
            "enabled": False,
            "context_label": label,
        }

    transcript = "\n\n".join(
        f"{m.get('role', 'user').upper()}: {m.get('content', '')}" for m in messages
    )
    user = (
        f"Workspace context:\n\"\"\"\n{ctx_text}\n\"\"\"\n\n"
        f"Conversation so far (reply to the latest USER turn):\n{transcript}"
    )
    raw = call_llm(
        SYSTEM, user, model=model or creds.model, api_key=creds.api_key,
        stage="assistant", workspace_slug=workspace.slug,
    )
    if raw is None:
        return {"reply": "(no response from the model)", "enabled": True, "context_label": label}
    return {"reply": raw.strip(), "enabled": True, "context_label": label}
