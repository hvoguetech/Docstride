"""Per-provider AI config API — the backend for the admin + owner dashboards (epic #356).

Config is set per PROVIDER (anthropic / openai / onyx), not per stage: a workspace
configures each provider's key once, and every AI stage on that provider inherits it.
The per-stage *model* still comes from the stage's registry default (so OpenAI chat vs
embedding stay distinct). Precedence + resolution live in services/ai_stage_resolver.py.

Two routers:
  * ``admin_router``  — platform **superadmin**, cross-workspace (by workspace_id). Sets the
    key for a provider, or hard-disables it for a workspace.
  * ``owner_router``  — workspace **owner**, their workspace (by slug). Sets/clears a
    per-provider override key; reads the effective resolution.

Provider slots are stored in the existing ai_stage_config / ai_stage_override tables with
``stage`` == the provider key. Keys are Fernet-encrypted, validated on save, never returned.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..core.crypto import encrypt_secret
from ..middleware.auth import get_current_user
from ..models.user import User
from ..models.workspace import Workspace
from ..models.ai_stage import AIStageConfig, AIStageOverride
from ..schemas.ai_stage import (
    ProviderConfigUpdate, ProviderOverrideUpdate, AdminProviderStatus, EffectiveProviderStatus,
)
from ..services import ai_stages
from ..services.ai_stage_resolver import resolve_stage
from ..services.llm_validation import validate_provider_key, LLMKeyError

admin_router = APIRouter()
owner_router = APIRouter()


# ── shared helpers ──────────────────────────────────────────────────────────────

def _require_superadmin(current_user: User) -> None:
    if not getattr(current_user, "is_superadmin", False):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Platform superadmin only")


def _workspace_or_404(db: Session, workspace_id) -> Workspace:
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if not ws:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    return ws


def _ws_owner_or_403(db: Session, slug: str, current_user: User) -> Workspace:
    ws = db.query(Workspace).filter(Workspace.slug == slug).first()
    if not ws:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    if ws.owner_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Workspace owner only")
    return ws


def _provider_or_404(provider: str):
    if not ai_stages.is_provider(provider):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Unknown AI provider {provider!r}")
    return ai_stages.get_provider(provider)


def _validate_or_422(provider: str, key: str) -> None:
    try:
        validate_provider_key(provider, key)
    except LLMKeyError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))


def _provider_meta(provider: str) -> dict:
    p = ai_stages.get_provider(provider)
    briefs = ai_stages.stage_briefs_for_provider(provider)
    return {
        "provider": provider,
        "label": p.label,
        "kinds": list(ai_stages.kinds_for_provider(provider)),
        "stage_count": len(briefs),
        "stages": briefs,
    }


# ── admin (superadmin, cross-workspace) ──────────────────────────────────────────

@admin_router.get("/workspaces")
async def admin_list_workspaces(db: Session = Depends(get_db),
                                current_user: User = Depends(get_current_user)):
    """All workspaces, for the cross-workspace config grid (superadmin only)."""
    _require_superadmin(current_user)
    rows = db.query(Workspace).order_by(Workspace.name).all()
    return [{"id": str(w.id), "name": w.name, "slug": w.slug} for w in rows]


@admin_router.get("/workspaces/{workspace_id}/providers", response_model=list[AdminProviderStatus])
async def admin_list_providers(workspace_id: str, db: Session = Depends(get_db),
                               current_user: User = Depends(get_current_user)):
    _require_superadmin(current_user)
    ws = _workspace_or_404(db, workspace_id)
    rows = {c.stage: c for c in db.query(AIStageConfig).filter(AIStageConfig.workspace_id == ws.id).all()}
    out = []
    for provider in ai_stages.PROVIDER_KEYS:
        c = rows.get(provider)
        out.append(AdminProviderStatus(
            **_provider_meta(provider),
            has_key=bool(c and c.api_key_enc),
            disabled=bool(c and c.disabled),
        ))
    return out


@admin_router.put("/workspaces/{workspace_id}/providers/{provider}", response_model=AdminProviderStatus)
async def admin_set_provider(workspace_id: str, provider: str, data: ProviderConfigUpdate,
                             db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    _require_superadmin(current_user)
    ws = _workspace_or_404(db, workspace_id)
    _provider_or_404(provider)
    cfg = (db.query(AIStageConfig)
           .filter(AIStageConfig.workspace_id == ws.id, AIStageConfig.stage == provider).first())
    if cfg is None:
        cfg = AIStageConfig(workspace_id=ws.id, stage=provider, provider=provider,
                            created_by_id=current_user.id)
        db.add(cfg)
    cfg.provider = provider
    if data.api_key is not None:
        val = data.api_key.strip()
        if val:
            _validate_or_422(provider, val)
            cfg.api_key_enc = encrypt_secret(val)
        else:
            cfg.api_key_enc = None
    if data.disabled is not None:
        cfg.disabled = data.disabled
    db.commit()
    return AdminProviderStatus(**_provider_meta(provider),
                               has_key=bool(cfg.api_key_enc), disabled=bool(cfg.disabled))


@admin_router.delete("/workspaces/{workspace_id}/providers/{provider}", status_code=status.HTTP_204_NO_CONTENT)
async def admin_clear_provider(workspace_id: str, provider: str, db: Session = Depends(get_db),
                               current_user: User = Depends(get_current_user)):
    _require_superadmin(current_user)
    ws = _workspace_or_404(db, workspace_id)
    _provider_or_404(provider)
    cfg = (db.query(AIStageConfig)
           .filter(AIStageConfig.workspace_id == ws.id, AIStageConfig.stage == provider).first())
    if cfg is not None:
        db.delete(cfg); db.commit()
    return


# ── owner (workspace owner, self) ────────────────────────────────────────────────

def _effective_provider(db: Session, ws_id, provider: str) -> EffectiveProviderStatus:
    """Resolve a representative stage of the provider — every stage on the provider
    shares its slot, so the resolution (source/available) is uniform for the slot."""
    stages = ai_stages.stages_for_provider(provider)
    rep = stages[0] if stages else provider
    res = resolve_stage(db, ws_id, rep)
    override = (db.query(AIStageOverride)
                .filter(AIStageOverride.workspace_id == ws_id, AIStageOverride.stage == provider).first())
    admin = (db.query(AIStageConfig)
             .filter(AIStageConfig.workspace_id == ws_id, AIStageConfig.stage == provider).first())
    return EffectiveProviderStatus(
        **_provider_meta(provider),
        available=res.available, source=res.source,
        has_owner_override=bool(override and override.api_key_enc),
        admin_disabled=bool(admin and admin.disabled),
        reason=res.reason,
    )


@owner_router.get("", response_model=list[EffectiveProviderStatus])
async def owner_list_providers(slug: str, db: Session = Depends(get_db),
                               current_user: User = Depends(get_current_user)):
    ws = _ws_owner_or_403(db, slug, current_user)
    return [_effective_provider(db, ws.id, p) for p in ai_stages.PROVIDER_KEYS]


@owner_router.put("/{provider}", response_model=EffectiveProviderStatus)
async def owner_set_override(slug: str, provider: str, data: ProviderOverrideUpdate,
                             db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    ws = _ws_owner_or_403(db, slug, current_user)
    _provider_or_404(provider)
    # A hard-disabled provider can't be enabled by the owner.
    admin = (db.query(AIStageConfig)
             .filter(AIStageConfig.workspace_id == ws.id, AIStageConfig.stage == provider).first())
    if admin is not None and admin.disabled:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="This provider is disabled by the platform admin.")
    ov = (db.query(AIStageOverride)
          .filter(AIStageOverride.workspace_id == ws.id, AIStageOverride.stage == provider).first())
    if ov is None:
        ov = AIStageOverride(workspace_id=ws.id, stage=provider, provider=provider)
        db.add(ov)
    ov.provider = provider
    if data.api_key is not None:
        val = data.api_key.strip()
        if val:
            _validate_or_422(provider, val)
            ov.api_key_enc = encrypt_secret(val)
        else:
            ov.api_key_enc = None
    db.commit()
    return _effective_provider(db, ws.id, provider)


@owner_router.delete("/{provider}", status_code=status.HTTP_204_NO_CONTENT)
async def owner_clear_override(slug: str, provider: str, db: Session = Depends(get_db),
                               current_user: User = Depends(get_current_user)):
    ws = _ws_owner_or_403(db, slug, current_user)
    _provider_or_404(provider)
    ov = (db.query(AIStageOverride)
          .filter(AIStageOverride.workspace_id == ws.id, AIStageOverride.stage == provider).first())
    if ov is not None:
        db.delete(ov); db.commit()
    return
