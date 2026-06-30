"""Resolve a workspace's Anthropic credentials (BYO key → platform env fallback).

A workspace owner can store its own encrypted ANTHROPIC_API_KEY (WorkspaceLLMConfig);
when set it is used instead of settings.ANTHROPIC_API_KEY for that workspace's spec
scoring + extraction. The spec stages resolve from a document → repository → workspace.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from sqlalchemy.orm import Session

from ..core.config import settings
from ..core.crypto import decrypt_secret
from ..models.workspace_llm import WorkspaceLLMConfig
from ..models.repository import Repository


@dataclass
class AnthropicCreds:
    api_key: Optional[str]   # resolved key (workspace BYO or platform env); None if neither
    model: str               # resolved model (workspace override or platform default)
    source: str              # 'workspace' | 'platform' | 'none'

    @property
    def enabled(self) -> bool:
        return bool(settings.SPEC_EXTRACTION_ENABLED and self.api_key)


def get_config(db: Session, workspace_id) -> Optional[WorkspaceLLMConfig]:
    if workspace_id is None:
        return None
    return (
        db.query(WorkspaceLLMConfig)
        .filter(WorkspaceLLMConfig.workspace_id == workspace_id)
        .first()
    )


def resolve_for_workspace(db: Session, workspace_id) -> AnthropicCreds:
    cfg = get_config(db, workspace_id)
    ws_key = decrypt_secret(cfg.anthropic_api_key_enc) if (cfg and cfg.anthropic_api_key_enc) else None
    if ws_key:
        model = (cfg.anthropic_model if cfg and cfg.anthropic_model else None) or settings.SPEC_EXTRACTION_MODEL
        return AnthropicCreds(api_key=ws_key, model=model, source="workspace")
    env_key = settings.ANTHROPIC_API_KEY
    if env_key:
        return AnthropicCreds(api_key=env_key, model=settings.SPEC_EXTRACTION_MODEL, source="platform")
    return AnthropicCreds(api_key=None, model=settings.SPEC_EXTRACTION_MODEL, source="none")


def resolve_for_repository(db: Session, repository: Optional[Repository]) -> AnthropicCreds:
    ws_id = repository.workspace_id if repository is not None else None
    return resolve_for_workspace(db, ws_id)


def resolve_for_document(db: Session, document) -> AnthropicCreds:
    repository = (
        db.query(Repository).filter(Repository.id == document.repository_id).first()
        if document is not None else None
    )
    return resolve_for_repository(db, repository)
