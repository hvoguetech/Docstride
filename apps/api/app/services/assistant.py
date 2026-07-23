"""In-app Assistant — context-aware, read-only Q&A across repo tabs (atlas #253).

A general assistant that answers questions about whatever the user is currently viewing —
an issue, an agent run, a note, or a tab — grounded in that entity's data. Read-only by
design: it explains, summarizes, and suggests next steps, but it never mutates and never
claims to have acted. Actions stay with the human (accountability-sits-with-humans).

Reuses the per-workspace Anthropic key + call_llm, mirroring the Spec Agent.
"""

from __future__ import annotations

import logging
from typing import Optional

from sqlalchemy.orm import Session

from ..models.repository import Repository
from . import ai_stage_resolver
from .llm import call_llm

logger = logging.getLogger(__name__)

_MAX_CTX = 6000  # budget for the assembled context block

SYSTEM = (
    "You are the in-app assistant for an AI-native project-management platform. Answer "
    "concisely and helpfully about what the user is currently viewing, grounded ONLY in the "
    "context provided below. If the context does not contain the answer, say so plainly "
    "rather than guessing. You are READ-ONLY: you may explain, summarize, and suggest next "
    "steps, but you never take actions or claim to have changed anything — the human acts."
)

# Human labels for the repo tabs (keep in sync with the web AssistantPane).
TAB_LABELS = {
    "issues": "Issues", "runs": "Runs", "notes": "Notes", "board": "Board", "ci": "CI",
    "releases": "Releases", "automations": "Automations", "docs": "Documents",
    "rework": "Rework", "directions": "Directions", "groups": "Groups",
    "settings": "Settings", "specs": "Specs",
}


def _clip(s: Optional[str], n: int) -> str:
    s = (s or "").strip()
    return s if len(s) <= n else s[:n] + "…"


def _enum(v) -> str:
    return v.value if hasattr(v, "value") else str(v)


def _assemble_context(db: Session, repository: Repository, owner: str, repo: str,
                      context: dict) -> tuple[str, str]:
    """Build a grounded context block + a human label for the current view. Best-effort:
    an unresolvable entity degrades to a tab-level description, never raises."""
    kind = (context or {}).get("kind") or ""
    ref = (context or {}).get("ref")
    ent_id = (context or {}).get("id")
    tab_label = TAB_LABELS.get(kind, kind or "overview")

    parts = [f"Repository: {owner}/{repo}"]

    try:
        if kind == "issue" and ref:
            from . import issue_graph
            num = str(ref).lstrip("#")
            issue = issue_graph.resolve_issue(db, repository.id, num)
            if issue is not None:
                labels = ", ".join(sorted(l.name for l in getattr(issue, "labels", []) or [])) or "none"
                parts.append(
                    f"Viewing issue #{issue.number}: {issue.title}\n"
                    f"State: {_enum(issue.state)} | Status: {_enum(getattr(issue, 'status', '') )} | "
                    f"Priority: {_enum(getattr(issue, 'priority', ''))} | Type: {_enum(getattr(issue, 'type', ''))}\n"
                    f"Labels: {labels}\n\n"
                    f"Body:\n{_clip(issue.body, 2000)}"
                )
                return "\n".join(parts)[:_MAX_CTX], f"Issues · #{issue.number}"
            parts.append(f"(Issue #{num} could not be found in this repository.)")
            return "\n".join(parts)[:_MAX_CTX], f"Issues · #{num}"

        if kind == "run" and ent_id:
            from ..models.agent_trace import AgentRun
            run = (db.query(AgentRun)
                   .filter(AgentRun.id == ent_id, AgentRun.repository_id == repository.id)
                   .first())
            if run is not None:
                parts.append(
                    "Viewing an agent run.\n"
                    f"Agent: {getattr(run, 'agent_name', None) or 'unknown'} | "
                    f"Model: {getattr(run, 'model', None) or 'unknown'} | "
                    f"Source: {getattr(run, 'session_source', None) or 'unknown'} | "
                    f"Status: {_enum(getattr(run, 'status', '') ) or 'unknown'}\n"
                    f"Branch: {getattr(run, 'git_branch', None) or '—'} | "
                    f"Commit: {getattr(run, 'git_commit', None) or '—'}"
                )
                return "\n".join(parts)[:_MAX_CTX], "Runs"
            parts.append("(That run could not be found in this repository.)")
            return "\n".join(parts)[:_MAX_CTX], "Runs"

        if kind == "note" and ent_id:
            from ..models.note import Note
            note = (db.query(Note)
                    .filter(Note.id == ent_id, Note.repository_id == repository.id)
                    .first())
            if note is not None:
                tags = ", ".join(note.tags or []) or "none"
                parts.append(
                    f"Viewing a note: {note.title or '(untitled)'}\n"
                    f"Tags: {tags}\n\n{_clip(note.body, 2500)}"
                )
                return "\n".join(parts)[:_MAX_CTX], "Notes"
            parts.append("(That note could not be found in this repository.)")
            return "\n".join(parts)[:_MAX_CTX], "Notes"
    except Exception as e:  # pragma: no cover — context is best-effort, never fatal
        logger.debug("assistant context assembly degraded: %s", e)

    # Tab-level (list pages, board, ci, overview, or anything unresolved).
    parts.append(f"Viewing the {tab_label} view of this repository.")
    return "\n".join(parts)[:_MAX_CTX], tab_label


def chat(db: Session, repository: Repository, owner: str, repo: str,
         context: dict, messages: list[dict], refs: Optional[list] = None,
         model: Optional[str] = None) -> dict:
    """One conversational turn. messages = [{role, content}], newest last. context describes
    the current view ({kind, ref?, id?}). ``refs`` = specs/issues the user pulled in via the
    ``#`` picker ([{kind:'doc', id} | {kind:'issue', ref:'#N'}]); they're resolved and injected
    as a bounded "Referenced context" block, reusing the Spec Agent's resolver (#238). Returns
    {reply, enabled, context_label, resolved_refs}."""
    ctx_text, label = _assemble_context(db, repository, owner, repo, context or {})

    # Resolve #-references BEFORE the key gate so the pane can show chips even when the LLM is
    # off. Issues also come from bare #N in the latest user message.
    latest_user = next((m.get("content", "") for m in reversed(messages)
                        if m.get("role", "user") == "user"), "")
    ref_block, resolved_refs = "", []
    try:
        from . import spec_agent
        ref_block, resolved_refs = spec_agent._gather_references(db, repository, latest_user, refs)
    except Exception as e:  # pragma: no cover — references are best-effort, never fatal
        logger.debug("assistant reference resolution skipped: %s", e)

    creds = ai_stage_resolver.effective_creds_for_repository(db, repository, "assistant")
    if not creds.api_key:
        return {
            "reply": "The assistant isn't configured for this workspace yet — set an "
                     "Anthropic API key in workspace settings to enable it.",
            "enabled": False,
            "context_label": label,
            "resolved_refs": resolved_refs,
        }

    transcript = "\n\n".join(
        f"{m.get('role', 'user').upper()}: {m.get('content', '')}" for m in messages
    )
    referenced = f"\n{ref_block}\n" if ref_block else ""
    user = (
        f"Context for the user's current view:\n\"\"\"\n{ctx_text}\n\"\"\"\n"
        f"{referenced}\n"
        f"Conversation so far (reply to the latest USER turn):\n{transcript}"
    )
    raw = call_llm(SYSTEM, user, model=model or creds.model, api_key=creds.api_key)
    if raw is None:
        return {"reply": "(no response from the model)", "enabled": True,
                "context_label": label, "resolved_refs": resolved_refs}
    return {"reply": raw.strip(), "enabled": True, "context_label": label,
            "resolved_refs": resolved_refs}
