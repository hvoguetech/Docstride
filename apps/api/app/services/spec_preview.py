"""Spec → HTML prototype (atlas — the /preview command).

Given a spec (a specific revision, else the current/live one), ask the LLM to produce a single
self-contained HTML page that visually renders a clickable prototype of the described product — no
external resources. Rendered read-only in the Builder Preview pane (a sandboxed iframe). In-process
(a blocking LLM call, like onboard/refine); the endpoint is a sync ``def`` so FastAPI runs it off the
event loop.
"""

from __future__ import annotations

import logging
import re as _re
from typing import Optional

from sqlalchemy.orm import Session

from ..models.document import Document, DocumentRevision
from ..models.repository import Repository
from ..services import ai_stage_resolver, llm

logger = logging.getLogger(__name__)

_PREVIEW_SYSTEM = (
    "You are a senior product prototyper. Given a product specification, write a SINGLE-FILE React "
    "prototype that renders an interactive, clickable mockup of the product — realistic screens, "
    "navigation between them, and representative sample data. It runs in a harness that already loads "
    "React 18 (globals: React, ReactDOM) and Babel, and mounts your `App` component into #root.\n\n"
    "STRICT rules:\n"
    "- Output ONLY JSX/JavaScript code — NO markdown fences, NO <html>/<script> wrapper, NO explanation.\n"
    "- Define a component named `App` (plus any sub-components/helpers). Do NOT `import` anything and do "
    "NOT call ReactDOM.render / createRoot — the harness renders <App/> for you.\n"
    "- Use React hooks via the globals (`const { useState, useEffect, useMemo, useRef } = React;` is "
    "already provided — just use useState etc. directly).\n"
    "- Style with Tailwind utility classNames (the harness loads Tailwind) and/or inline styles. Do NOT "
    "fetch from the network or reference external assets; use inline SVG / emoji / data-URIs for imagery.\n"
    "- Make it polished and modern, and cover the spec's key screens and flows with in-memory state.\n"
    "- COMPACT + COMPLETE (critical): prototype ONLY the 2–4 most important screens; keep the ENTIRE "
    "file well under ~350 lines with concise code and modest sample data. Brevity is REQUIRED — you "
    "MUST finish the file with valid, fully-closed JSX and a defined `App`; NEVER get cut off "
    "mid-component. A small complete prototype is far better than a large truncated one."
)


def _resolve_content(db: Session, document: Document, revision_number: Optional[int]) -> tuple[str, Optional[int]]:
    """The content_text of the requested revision (else the current/live one) + its number."""
    rev = None
    if revision_number is not None:
        rev = (db.query(DocumentRevision)
               .filter(DocumentRevision.document_id == document.id,
                       DocumentRevision.revision_number == revision_number).first())
    if rev is None and document.current_revision_id:
        rev = db.query(DocumentRevision).filter(DocumentRevision.id == document.current_revision_id).first()
    text = ((rev.content_text if rev else "") or "").strip()
    return text, (rev.revision_number if rev else None)


def _strip_fences(text: Optional[str]) -> str:
    t = (text or "").strip()
    if t.startswith("```"):
        t = _re.sub(r"^```[a-zA-Z]*\n?", "", t)
        t = _re.sub(r"\n?```$", "", t).strip()
    return t


def generate_html(db: Session, document: Document, *, revision_number: Optional[int] = None,
                  instruction: Optional[str] = None) -> tuple[Optional[str], Optional[int]]:
    """Generate a self-contained HTML prototype for the spec's chosen revision. ``instruction`` is an
    optional freeform steer from `/preview <prompt>` (e.g. "design inspired by Google Cloud"). Returns
    (html, rev). html is None when there's no content or no configured LLM key for the spec's scope."""
    content, rev_num = _resolve_content(db, document, revision_number)
    if not content:
        return None, rev_num
    repo = (db.query(Repository).filter(Repository.id == document.repository_id).first()
            if document.repository_id else None)

    # External override (Commands tab): if the workspace/repo binds the `preview` capability to a
    # command, dispatch to it and use its {html}. Best-effort — on dispatch/contract failure we fall
    # back to the built-in LLM so a preview never hard-fails on a misbehaving external generator.
    from ..services import capability_override, capability_contract, command_dispatch
    override = capability_override.resolve(db, repo, "preview") if repo is not None else None
    if override is not None:
        try:
            out = command_dispatch.dispatch_sync(db, override, {
                "capability": "preview",
                "contract_version": capability_contract.CONTRACT_VERSION,
                "document_id": str(document.id), "title": document.title,
                "revision_number": rev_num, "current_spec": content,
                "instruction": (instruction or ""),
            })
            html = _strip_fences(capability_contract.validate("preview", out).get("html")) or None
            if html:
                return html, rev_num
        except Exception:
            logger.warning("preview capability override failed; falling back to built-in", exc_info=True)
    creds = (ai_stage_resolver.effective_creds_for_repository(db, repo, "spec_writer")
             if repo is not None
             else ai_stage_resolver.effective_creds(db, document.workspace_id, "spec_writer"))
    if creds is None or not creds.api_key:
        return None, rev_num
    ws = getattr(document, "workspace", None)
    ws_slug = ws.slug if ws is not None else None
    steer = (instruction or "").strip()
    steer_block = f"\n\nAdditional guidance for this prototype (follow it): {steer[:2000]}" if steer else ""
    prompt = (f'Product specification titled "{document.title}":\n\n'
              f'"""\n{content[:60000]}\n"""{steer_block}\n\nProduce the prototype now.')
    html = llm.call_llm(_PREVIEW_SYSTEM, prompt, model=creds.model, api_key=creds.api_key,
                        stage="spec_writer", workspace_slug=ws_slug,
                        provider=getattr(creds, "provider", None), max_tokens=16384)
    return (_strip_fences(html) or None), rev_num
