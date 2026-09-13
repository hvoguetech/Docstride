"""Prompt registry resolver + publisher (docs/prompt-registry-plan.md).

Stages resolve their editable prompt (system_text + user_preamble) through `resolve`, with
precedence repository → workspace → platform → code default. Only the rubric is editable;
each stage composes its locked structural tail in code.

Publishing is human-only/owner-only (enforced at the API layer) and append-only: a new
version deactivates the prior active row for that (key, scope-instance).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from sqlalchemy.orm import Session

from ..models.prompt_template import PromptTemplate
from ..models.repository import Repository

# ── Code defaults (always-present fallback; the seed for what an override starts from) ──
# Keep only the editable rubric here; the structural JSON contract lives in each stage.
DEFAULTS: dict[str, dict] = {
    "spec.scoring": {
        "system_text": (
            "You are a senior reviewer scoring the QUALITY of a software specification "
            "document. Score each attribute from 0 (poor) to 100 (excellent). Be critical "
            "and specific. For each attribute give a one-line rationale and quote a short "
            "verbatim span copied exactly from the document as `source_span`. Respond with "
            "ONLY a JSON object, no prose, no code fences."
        ),
        "user_preamble": "",
    },
    "spec.agent": {
        "system_text": (
            "You are a senior spec-refinement assistant. You help the user improve a "
            "software specification: answer questions, suggest improvements, and when asked "
            "to change the spec, rewrite it well (clear, complete, testable). When you "
            "propose a change, output the FULL revised spec inside a single FOUR-backtick fenced "
            "block ````proposed-spec ... ```` and keep your prose reply short. Use four backticks "
            "for that wrapper so any ```mermaid diagrams or ```code fences inside the spec are kept "
            "intact. The document editor renders GitHub-flavored markdown — use ```mermaid diagrams, "
            "tables and > [!TIP] callouts where they make the spec clearer. Never invent facts "
            "the user hasn't provided; ask if unsure."
        ),
        "user_preamble": "",
    },
    "spec.structure": {
        "system_text": (
            "You audit whether a software specification contains the required structural "
            "elements for its type. For each required element decide present / weak / missing, "
            "quote a verbatim span as evidence when present or weak, and give a concrete "
            "suggestion to add or strengthen it. Be strict: 'present' means the element is "
            "clearly and substantively covered. Respond with ONLY a JSON object, no prose, "
            "no code fences."
        ),
        "user_preamble": "",
    },
    "spec.extraction": {
        "system_text": (
            "You extract a verification plan from a software specification document. "
            "You DRAFT proposals for human review — you never finalize anything. "
            "For every acceptance criterion and every test-case spec you MUST quote a "
            "verbatim span copied exactly from the document as `source_span` (used to "
            "verify you did not fabricate it). If the document is not a spec/PRD, return "
            "empty lists. Respond with ONLY a JSON object, no prose, no code fences."
        ),
        "user_preamble": "",
    },
    "chat.intent_router": {
        # Editable INSTRUCTION for the Builder-chat intent classifier. The intent MENU (the keys the
        # dispatcher acts on) and the JSON output contract are appended in code (intent_router.classify)
        # and are NOT editable here — an override tunes only how the router decides between actions.
        "system_text": (
            "You are the intent router for a product-spec chat assistant. Read the user's latest "
            "message in context and pick the ONE action that best serves them. Prefer a concrete "
            "action (create a spec, edit the attached spec, search, make a file) when the user clearly "
            "asks for it; choose plain chat for questions, discussion, or brainstorming; choose "
            "clarify ONLY when genuinely torn between actions."
        ),
        "user_preamble": "",
    },
    "spec.writer": {
        # Editable RUBRIC (voice/quality) only. The structural contract — the stable
        # ID conventions (FR-N/AC-N…), the `**AC-1** (verifies FR-1): …` format, the
        # Open-questions format, and "output only the Markdown spec" — is LOCKED in
        # spec_writer._STRUCTURAL_TAIL and always appended, so an override can tune the
        # voice without breaking downstream structuring / open-question parsing.
        "system_text": (
            "You are an expert product/technical spec writer. From a short idea you "
            "produce ONE clear, well-structured product specification in GitHub-flavored "
            "Markdown. Be concrete and testable; do not invent scope the idea doesn't "
            "imply — where the idea is genuinely ambiguous, add a short 'Open questions' "
            "section instead of guessing."
        ),
        "user_preamble": "",
    },
}


@dataclass
class ResolvedPrompt:
    key: str
    system: str
    preamble: str
    version: int          # 0 == code default (no DB row)
    scope: str            # repository | workspace | platform | code


def _active(db: Session, key: str, scope_type: str, *, workspace_id=None, repository_id=None):
    q = db.query(PromptTemplate).filter(
        PromptTemplate.key == key,
        PromptTemplate.scope_type == scope_type,
        PromptTemplate.is_active.is_(True),
    )
    q = q.filter(PromptTemplate.workspace_id == workspace_id)
    q = q.filter(PromptTemplate.repository_id == repository_id)
    return q.order_by(PromptTemplate.version.desc()).first()


def resolve(db: Session, key: str, repository: Optional[Repository]) -> ResolvedPrompt:
    """Most-specific active prompt for `key` given a repository, falling back to code."""
    if repository is not None:
        row = _active(db, key, "repository", repository_id=repository.id)
        if row:
            return ResolvedPrompt(key, row.system_text, row.user_preamble or "", row.version, "repository")
        if repository.workspace_id is not None:
            row = _active(db, key, "workspace", workspace_id=repository.workspace_id)
            if row:
                return ResolvedPrompt(key, row.system_text, row.user_preamble or "", row.version, "workspace")
    row = _active(db, key, "platform")
    if row:
        return ResolvedPrompt(key, row.system_text, row.user_preamble or "", row.version, "platform")

    d = DEFAULTS.get(key)
    if d is None:
        raise KeyError(f"unknown prompt key: {key}")
    return ResolvedPrompt(key, d["system_text"], d.get("user_preamble", ""), 0, "code")


def resolve_for_workspace(db: Session, key: str, workspace) -> ResolvedPrompt:
    """Effective prompt at the workspace level (workspace → platform → code), ignoring any
    repository overrides. Used by the workspace-scope editor view."""
    if workspace is not None:
        row = _active(db, key, "workspace", workspace_id=workspace.id)
        if row:
            return ResolvedPrompt(key, row.system_text, row.user_preamble or "", row.version, "workspace")
    row = _active(db, key, "platform")
    if row:
        return ResolvedPrompt(key, row.system_text, row.user_preamble or "", row.version, "platform")
    d = DEFAULTS.get(key)
    if d is None:
        raise KeyError(f"unknown prompt key: {key}")
    return ResolvedPrompt(key, d["system_text"], d.get("user_preamble", ""), 0, "code")


def active_override(db: Session, key: str, scope_type: str, *, workspace_id=None, repository_id=None):
    """The active row published directly at one scope-instance (or None)."""
    return _active(db, key, scope_type, workspace_id=workspace_id, repository_id=repository_id)


def history(db: Session, key: str, scope_type: str, *, workspace_id=None, repository_id=None):
    """All versions for one (key, scope-instance), newest first — the audit trail."""
    return (
        db.query(PromptTemplate)
        .filter(
            PromptTemplate.key == key,
            PromptTemplate.scope_type == scope_type,
            PromptTemplate.workspace_id == workspace_id,
            PromptTemplate.repository_id == repository_id,
        )
        .order_by(PromptTemplate.version.desc())
        .all()
    )


def publish(
    db: Session,
    *,
    key: str,
    scope_type: str,
    system_text: str,
    user_preamble: Optional[str],
    created_by_id,
    note: Optional[str] = None,
    workspace_id=None,
    repository_id=None,
) -> PromptTemplate:
    """Publish a new active version for (key, scope-instance); deactivate the prior active.

    Append-only: never mutates an existing row. Caller enforces human-only / owner-only and
    owns the transaction (commits)."""
    if key not in DEFAULTS:
        raise KeyError(f"unknown prompt key: {key}")
    prior = _active(db, key, scope_type, workspace_id=workspace_id, repository_id=repository_id)
    next_version = (prior.version + 1) if prior else 1
    if prior is not None:
        prior.is_active = False
    row = PromptTemplate(
        key=key,
        scope_type=scope_type,
        workspace_id=workspace_id,
        repository_id=repository_id,
        version=next_version,
        system_text=system_text,
        user_preamble=user_preamble,
        is_active=True,
        note=note,
        created_by_id=created_by_id,
    )
    db.add(row)
    db.flush()
    return row


def clear_override(db: Session, *, key: str, scope_type: str, workspace_id=None, repository_id=None) -> int:
    """Deactivate the active override at one scope-instance (fall back to the next level up).
    Returns the number of rows deactivated."""
    row = _active(db, key, scope_type, workspace_id=workspace_id, repository_id=repository_id)
    if row is None:
        return 0
    row.is_active = False
    db.flush()
    return 1
