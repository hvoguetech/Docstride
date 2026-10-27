"""Prompt registry API — view + override editable LLM prompts at repo and workspace scope.

Reads are open to anyone with access; **publishing/clearing is human-only and owner-only**
(repo owner for repository overrides, workspace owner for workspace defaults), matching the
accountability model. Each publish is a new immutable version (the history is the audit
trail). See docs/prompt-registry-plan.md.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..core.access import ensure_repo_access
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..models.user import User
from ..models.workspace import Workspace
from ..models.repository import Repository
from ..services import prompt_registry
from ..schemas.prompt_template import (
    PromptTemplateResponse, PromptPublish, EffectivePrompt,
)
from ..core.actors import acts_as_agent

prompts_repo_router = APIRouter()
prompts_ws_router = APIRouter()


def _require_human(current_user: User) -> None:
    if acts_as_agent(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Accountability action: only a human can edit a prompt",
        )


def _known_key_or_404(key: str) -> None:
    if key not in prompt_registry.DEFAULTS:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Unknown prompt key: {key}")


def _repo_or_404(owner: str, repo: str, db: Session, current_user: User) -> Repository:
    repository = (
        db.query(Repository).join(User, Repository.owner_id == User.id)
        .filter(User.username == owner, Repository.name == repo)
        .first()
    )
    if not repository:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")
    ensure_repo_access(repository, current_user, db)
    return repository


def _ws_or_404(slug: str, db: Session, current_user: User) -> Workspace:
    ws = db.query(Workspace).filter(Workspace.slug == slug).first()
    if not ws:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    return ws


def _serialize_history(rows) -> list[PromptTemplateResponse]:
    return [PromptTemplateResponse.model_validate(r) for r in rows]


# Human-facing metadata for the editable prompt keys (the registry stores only prompt text).
KEY_META = {
    "spec.scoring": {
        "label": "Spec quality scoring",
        "description": "LLM scoring of a spec's quality attributes (0–100). Advisory — feeds the "
                       "Spec Advisor; does not block gates.",
    },
    "spec.agent": {
        "label": "Spec assistant",
        "description": "The AI assistant that drafts and refines specs in the document chat.",
    },
    "spec.structure": {
        "label": "Spec structure extraction",
        "description": "Extracts the required structure (sections + acceptance criteria) from a "
                       "spec body.",
    },
    "spec.extraction": {
        "label": "Spec extraction (verification plan)",
        "description": "Drafts acceptance criteria + test-case specs from a spec on ingest, each "
                       "with a verbatim source span.",
    },
    "spec.writer": {
        "label": "Spec writer (draft from an idea)",
        "description": "Drafts a full spec from a short idea. Editable rubric (voice/quality) only — "
                       "the stable ID + acceptance-criteria format is locked in code so structuring "
                       "keeps working.",
    },
}


# ── list editable keys (both scopes reuse the same registry) ───────────────────

@prompts_repo_router.get("", response_model=list[dict])
async def list_repo_prompts(
    owner: str, repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """The editable prompt keys (label + description) this project can override."""
    _repo_or_404(owner, repo, db, current_user)
    return [
        {"key": k,
         "label": KEY_META.get(k, {}).get("label", k),
         "description": KEY_META.get(k, {}).get("description", "")}
        for k in prompt_registry.DEFAULTS
    ]


# ── repository (project) scope ────────────────────────────────────────────────

@prompts_repo_router.get("/{key}", response_model=EffectivePrompt)
async def get_repo_prompt(
    owner: str, repo: str, key: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """The prompt this project would actually use for `key` (repo → workspace → platform →
    code), plus this project's own override (if any) and its version history."""
    _known_key_or_404(key)
    repository = _repo_or_404(owner, repo, db, current_user)
    resolved = prompt_registry.resolve(db, key, repository)
    override = prompt_registry.active_override(db, key, "repository", repository_id=repository.id)
    hist = prompt_registry.history(db, key, "repository", repository_id=repository.id)
    return EffectivePrompt(
        key=key, system_text=resolved.system, user_preamble=resolved.preamble,
        version=resolved.version, scope=resolved.scope,
        override=PromptTemplateResponse.model_validate(override) if override else None,
        history=_serialize_history(hist),
    )


@prompts_repo_router.put("/{key}", response_model=PromptTemplateResponse)
async def put_repo_prompt(
    owner: str, repo: str, key: str,
    body: PromptPublish,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Publish a repository (project) override — repo owner + human only."""
    _known_key_or_404(key)
    _require_human(current_user)
    repository = _repo_or_404(owner, repo, db, current_user)
    if repository.owner_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the project owner can edit prompts")
    row = prompt_registry.publish(
        db, key=key, scope_type="repository", repository_id=repository.id,
        system_text=body.system_text, user_preamble=body.user_preamble,
        note=body.note, created_by_id=current_user.id,
    )
    db.commit()
    db.refresh(row)
    return PromptTemplateResponse.model_validate(row)


@prompts_repo_router.delete("/{key}", status_code=status.HTTP_204_NO_CONTENT)
async def clear_repo_prompt(
    owner: str, repo: str, key: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Remove this project's override → fall back to the workspace/platform/code prompt."""
    _known_key_or_404(key)
    _require_human(current_user)
    repository = _repo_or_404(owner, repo, db, current_user)
    if repository.owner_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the project owner can edit prompts")
    prompt_registry.clear_override(db, key=key, scope_type="repository", repository_id=repository.id)
    db.commit()
    return


# ── workspace scope ───────────────────────────────────────────────────────────

@prompts_ws_router.get("/{key}", response_model=EffectivePrompt)
async def get_ws_prompt(
    slug: str, key: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """The workspace-level effective prompt (workspace → platform → code) + override + history."""
    _known_key_or_404(key)
    ws = _ws_or_404(slug, db, current_user)
    resolved = prompt_registry.resolve_for_workspace(db, key, ws)
    override = prompt_registry.active_override(db, key, "workspace", workspace_id=ws.id)
    hist = prompt_registry.history(db, key, "workspace", workspace_id=ws.id)
    return EffectivePrompt(
        key=key, system_text=resolved.system, user_preamble=resolved.preamble,
        version=resolved.version, scope=resolved.scope,
        override=PromptTemplateResponse.model_validate(override) if override else None,
        history=_serialize_history(hist),
    )


@prompts_ws_router.put("/{key}", response_model=PromptTemplateResponse)
async def put_ws_prompt(
    slug: str, key: str,
    body: PromptPublish,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Publish a workspace default — workspace owner + human only."""
    _known_key_or_404(key)
    _require_human(current_user)
    ws = _ws_or_404(slug, db, current_user)
    if ws.owner_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the workspace owner can edit prompts")
    row = prompt_registry.publish(
        db, key=key, scope_type="workspace", workspace_id=ws.id,
        system_text=body.system_text, user_preamble=body.user_preamble,
        note=body.note, created_by_id=current_user.id,
    )
    db.commit()
    db.refresh(row)
    return PromptTemplateResponse.model_validate(row)


@prompts_ws_router.delete("/{key}", status_code=status.HTTP_204_NO_CONTENT)
async def clear_ws_prompt(
    slug: str, key: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _known_key_or_404(key)
    _require_human(current_user)
    ws = _ws_or_404(slug, db, current_user)
    if ws.owner_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the workspace owner can edit prompts")
    prompt_registry.clear_override(db, key=key, scope_type="workspace", workspace_id=ws.id)
    db.commit()
    return
