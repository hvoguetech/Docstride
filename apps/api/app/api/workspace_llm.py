"""Per-workspace LLM credentials API — workspace owners bring their own Anthropic key.

Owner-only writes; the key is stored Fernet-encrypted and never returned (masked status
only). When set, it's used instead of the platform env key for this workspace's spec
scoring + extraction (services/workspace_llm.py resolves it).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..core.config import settings
from ..core.crypto import encrypt_secret
from ..middleware.auth import get_current_user
from ..models.user import User
from ..models.workspace import Workspace
from ..models.workspace_llm import WorkspaceLLMConfig
from ..schemas.workspace_llm import LLMCredentialsUpdate, LLMCredentialsStatus

router = APIRouter()


def _ws_owner_or_403(slug: str, db: Session, current_user: User) -> Workspace:
    ws = db.query(Workspace).filter(Workspace.slug == slug).first()
    if not ws:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    if ws.owner_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Workspace owner only")
    return ws


def _status(cfg: WorkspaceLLMConfig | None) -> LLMCredentialsStatus:
    has_key = bool(cfg and cfg.anthropic_api_key_enc)
    return LLMCredentialsStatus(
        has_anthropic_key=has_key,
        anthropic_model=(cfg.anthropic_model if cfg else None),
        using_workspace_key=has_key,  # workspace key takes precedence when present
        platform_key_available=bool(settings.ANTHROPIC_API_KEY),
    )


@router.get("", response_model=LLMCredentialsStatus)
async def get_llm_credentials(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Masked status of this workspace's Anthropic credentials (owner only)."""
    ws = _ws_owner_or_403(slug, db, current_user)
    cfg = db.query(WorkspaceLLMConfig).filter(WorkspaceLLMConfig.workspace_id == ws.id).first()
    return _status(cfg)


@router.put("", response_model=LLMCredentialsStatus)
async def set_llm_credentials(
    slug: str,
    data: LLMCredentialsUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Set this workspace's Anthropic key/model (owner only). None keeps the current value;
    empty string clears it (falls back to the platform env key)."""
    ws = _ws_owner_or_403(slug, db, current_user)
    cfg = db.query(WorkspaceLLMConfig).filter(WorkspaceLLMConfig.workspace_id == ws.id).first()
    if cfg is None:
        cfg = WorkspaceLLMConfig(workspace_id=ws.id)
        db.add(cfg)
    if data.anthropic_api_key is not None:
        cfg.anthropic_api_key_enc = encrypt_secret(data.anthropic_api_key) if data.anthropic_api_key.strip() else None
    if data.anthropic_model is not None:
        cfg.anthropic_model = data.anthropic_model.strip() or None
    db.commit()
    db.refresh(cfg)
    return _status(cfg)


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def clear_llm_credentials(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Remove this workspace's Anthropic config → fall back to the platform env key."""
    ws = _ws_owner_or_403(slug, db, current_user)
    cfg = db.query(WorkspaceLLMConfig).filter(WorkspaceLLMConfig.workspace_id == ws.id).first()
    if cfg is not None:
        db.delete(cfg)
        db.commit()
    return
