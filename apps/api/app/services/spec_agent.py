"""Spec Agent — conversational spec assistant (Spec Workspace Phase 3).

Reads the current spec + the conversation and replies. When the user asks to change the
spec, the model returns the FULL revised spec inside a FOUR-backtick ````proposed-spec fenced
block (four backticks so nested ```mermaid diagrams / ```code fences inside the spec don't
close the wrapper); we split that out as `proposed_content` so the UI can show a diff and let a
HUMAN apply it (propose → human applies → new revision). The agent never writes the doc itself —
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
from . import prompt_registry, ai_stage_resolver
from .llm import call_llm

logger = logging.getLogger(__name__)

PROMPT_KEY = "spec.agent"
# The proposal is wrapped in a fence of THREE-OR-MORE backticks tagged `proposed-spec` (the prompt
# asks for FOUR). We match the opener's backtick run, then close on the LAST bare fence line whose run
# is at least as long — so nested ```mermaid / ```code fences inside the spec live in the body instead
# of truncating it (the old fixed-3-backtick, first-close regex cut the spec at the first inner fence).
_OPEN_RE = re.compile(r"(`{3,})proposed-spec[^\n]*\n", re.IGNORECASE)
_FENCE_LINE_RE = re.compile(r"(?m)^[ \t]*(`{3,})[ \t]*\r?$")

# Bare "#N" issue references in the user's message (repo-scoped; see _gather_references).
_ISSUE_REF = re.compile(r"#(\d+)")
_MAX_REF_CHARS = 4000  # total budget for the injected "Referenced context" block


def _gather_references(db, repository, latest_user: str, explicit_refs) -> tuple[str, list]:
    """Resolve the specs/issues the user referenced and build a bounded context block +
    a resolved_refs list (atlas #238). Issues come from `#N` in the message and/or explicit
    picker refs; specs come from explicit picker refs by doc id. Repo-scoped and best-effort —
    unresolvable refs are reported (resolved=False) but never raise. Kept SEPARATE from the
    current-spec content and NOT part of assemble_context ranking."""
    from . import issue_graph
    from ..models.document import Document, DocumentRevision

    resolved: list = []
    parts: list = []
    used = 0

    def _emit(text: str) -> None:
        nonlocal used
        if used >= _MAX_REF_CHARS:
            return
        chunk = text[: _MAX_REF_CHARS - used]
        parts.append(chunk)
        used += len(chunk)

    # ── Issues: #N from the message + explicit issue refs ──
    nums: list = [int(m.group(1)) for m in _ISSUE_REF.finditer(latest_user or "")]
    for ref in (explicit_refs or []):
        if isinstance(ref, dict) and ref.get("kind") == "issue" and ref.get("ref"):
            try:
                nums.append(int(str(ref["ref"]).lstrip("#")))
            except (ValueError, TypeError):
                pass
    seen_issues: set = set()
    for n in nums:
        if n in seen_issues:
            continue
        seen_issues.add(n)
        issue = issue_graph.resolve_issue(db, repository.id, str(n))
        if issue is None:
            resolved.append({"kind": "issue", "ref": f"#{n}", "resolved": False})
            continue
        state = issue.state.value if hasattr(issue.state, "value") else str(issue.state)
        _emit(f"\n[issue #{issue.number}] {issue.title} ({state})\n{(issue.body or '')[:1000]}\n")
        resolved.append({"kind": "issue", "ref": f"#{issue.number}", "number": issue.number,
                         "title": issue.title, "resolved": True})

    # ── Specs/docs: explicit picker refs by doc id ──
    seen_docs: set = set()
    for ref in (explicit_refs or []):
        if not (isinstance(ref, dict) and ref.get("kind") == "doc" and ref.get("id")):
            continue
        did = str(ref["id"])
        if did in seen_docs:
            continue
        seen_docs.add(did)
        doc = db.query(Document).filter(
            Document.id == did, Document.repository_id == repository.id
        ).first()
        if doc is None:
            resolved.append({"kind": "doc", "id": did, "resolved": False})
            continue
        rev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
        excerpt = ((rev.content_text if rev else "") or "")[:2000]
        _emit(f"\n[spec: {doc.title}]\n{excerpt}\n")
        resolved.append({"kind": "doc", "id": did, "title": doc.title, "resolved": True})

    block = ""
    if parts:
        block = "Referenced context (the user pointed at these — use them):\n" + "".join(parts)
    return block.strip(), resolved


def _split_proposal(raw: str) -> tuple[str, Optional[str]]:
    """Pull the ````proposed-spec block out; return (reply_without_block, proposed_or_None).

    The wrapper fence may be 3+ backticks (the prompt asks for FOUR). We take the LAST closing fence
    whose backtick run is >= the opener's, so balanced inner fences (```mermaid, ```json, …) stay in
    the captured body instead of ending it early. An opener with no closer captures to end-of-text
    (best-effort), so a spec truncated by the token limit still round-trips its head."""
    text = raw or ""
    m = _OPEN_RE.search(text)
    if not m:
        return text.strip(), None
    open_ticks = len(m.group(1))
    body_start = m.end()
    closer = None
    for fm in _FENCE_LINE_RE.finditer(text, body_start):
        if len(fm.group(1)) >= open_ticks:
            closer = fm
    if closer is None:
        proposed = text[body_start:].strip()
        reply = text[: m.start()].strip()
    else:
        proposed = text[body_start:closer.start()].strip()
        reply = (text[: m.start()] + text[closer.end():]).strip()
    return (reply or "I've drafted a revised version — review the proposed changes."), (proposed or None)


def chat(db: Session, document: Document, messages: list[dict], model: Optional[str] = None,
         refs: Optional[list] = None) -> dict:
    """Run one turn. messages = [{role:'user'|'assistant', content}], newest last.
    ``refs`` = optional explicit references from the chat picker ([{kind:'issue'|'doc', ...}]).
    Returns {reply, proposed_content, enabled, resolved_refs}."""
    revision = (
        db.query(DocumentRevision)
        .filter(DocumentRevision.id == document.current_revision_id)
        .first()
    )
    content = (revision.content_text if revision else "") or ""
    repository = db.query(Repository).filter(Repository.id == document.repository_id).first()

    # Resolve referenced specs/issues (best-effort) BEFORE the creds gate so the caller always
    # gets resolved_refs (for chips), even when the LLM is disabled.
    latest_user = next((m.get("content", "") for m in reversed(messages)
                        if m.get("role", "user") == "user"), "")
    ref_block, resolved_refs = "", []
    if repository is not None:
        try:
            ref_block, resolved_refs = _gather_references(db, repository, latest_user, refs)
        except Exception as e:  # pragma: no cover - never fail the turn over a bad ref
            logger.debug("spec_agent reference resolution skipped: %s", e)

    creds = ai_stage_resolver.effective_creds_for_repository(db, repository, "spec_agent")
    if not creds.api_key:
        return {
            "reply": "The AI assistant isn't configured for this workspace yet — set an "
                     "Anthropic API key in workspace settings to enable it.",
            "proposed_content": None,
            "enabled": False,
            "resolved_refs": resolved_refs,
        }

    resolved = prompt_registry.resolve(db, PROMPT_KEY, repository)
    transcript = "\n\n".join(f"{m.get('role', 'user').upper()}: {m.get('content', '')}" for m in messages)
    referenced = f"\n{ref_block}\n" if ref_block else ""
    user = (
        f"You are helping refine the spec titled \"{document.title}\".\n\n"
        f"Current spec content:\n\"\"\"\n{content}\n\"\"\"\n"
        f"{referenced}\n"
        f"Conversation so far (reply to the latest USER turn):\n{transcript}\n\n"
        f"If the user is asking to change/improve/rewrite the spec, return the FULL revised "
        f"spec markdown wrapped in a FOUR-backtick fence exactly like:\n````proposed-spec\n"
        f"<entire new spec>\n````\n"
        f"Use four backticks for THIS wrapper so any ```mermaid diagrams, ```code samples or other "
        f"three-backtick fences inside the spec are preserved. The document editor renders "
        f"GitHub-flavored markdown — use ```mermaid diagrams, tables and > [!TIP] callouts where they "
        f"make the spec clearer.\nOtherwise just answer conversationally with no fenced block."
    )
    pre = (resolved.preamble or "").strip()
    raw = call_llm(resolved.system, f"{pre}\n\n{user}" if pre else user,
                   model=model or creds.model, api_key=creds.api_key, stage="spec-agent")
    if raw is None:
        return {"reply": "(no response from the model)", "proposed_content": None,
                "enabled": True, "resolved_refs": resolved_refs}
    reply, proposed = _split_proposal(raw)
    return {"reply": reply, "proposed_content": proposed, "enabled": True,
            "resolved_refs": resolved_refs}
