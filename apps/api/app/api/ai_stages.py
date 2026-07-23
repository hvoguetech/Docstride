"""Per-stage AI config API — the backend for the admin + owner dashboards (epic #356).

Two routers:
  * ``admin_router``  — platform **superadmin**, cross-workspace (by workspace_id). Sets/clears
    or hard-disables a (workspace, stage) config.
  * ``owner_router``  — workspace **owner**, their workspace (by slug). Sets/clears a per-stage
    override; reads the effective resolution.

Keys are Fernet-encrypted, validated on save, and never returned (masked has_* only).
Precedence + no-platform-fallback live in services/ai_stage_resolver.py.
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
    StageConfigUpdate, StageOverrideUpdate, AdminStageStatus, EffectiveStageStatus,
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


def _stage_or_404(stage: str):
    if not ai_stages.is_stage(stage):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Unknown AI stage {stage!r}")
    return ai_stages.get_stage(stage)


def _validate_or_422(provider: str, key: str) -> None:
    try:
        validate_provider_key(provider, key)
    except LLMKeyError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))


# ── admin (superadmin, cross-workspace) ──────────────────────────────────────────

@admin_router.get("/workspaces")
async def admin_list_workspaces(db: Session = Depends(get_db),
                                current_user: User = Depends(get_current_user)):
    """All workspaces, for the cross-workspace config grid (superadmin only)."""
    _require_superadmin(current_user)
    rows = db.query(Workspace).order_by(Workspace.name).all()
    return [{"id": str(w.id), "name": w.name, "slug": w.slug} for w in rows]


@admin_router.put("/workspaces/{workspace_id}/apply-all", response_model=list[AdminStageStatus])
async def admin_apply_all_stages(workspace_id: str, data: StageConfigUpdate,
                                 db: Session = Depends(get_db),
                                 current_user: User = Depends(get_current_user)):
    """Bulk "apply to all stages": set the same provider/model/key/disabled across every
    stage for one workspace (the dashboard's apply-to-all CTA). Validates the key once."""
    _require_superadmin(current_user)
    ws = _workspace_or_404(db, workspace_id)
    key_val = data.api_key.strip() if data.api_key is not None else None
    if key_val:
        # Validate once up front against the provided provider (or a sane default).
        _validate_or_422(data.provider or "anthropic", key_val)
    existing = {c.stage: c for c in db.query(AIStageConfig).filter(AIStageConfig.workspace_id == ws.id).all()}
    for key in ai_stages.AI_STAGES:
        cfg = existing.get(key)
        if cfg is None:
            cfg = AIStageConfig(workspace_id=ws.id, stage=key, created_by_id=current_user.id)
            db.add(cfg)
        if data.provider is not None:
            cfg.provider = data.provider.strip() or None
        if data.model is not None:
            cfg.model = data.model.strip() or None
        if data.api_key is not None:
            cfg.api_key_enc = encrypt_secret(key_val) if key_val else None
        if data.disabled is not None:
            cfg.disabled = data.disabled
    db.commit()
    return await admin_list_stages(workspace_id, db, current_user)  # type: ignore[arg-type]


@admin_router.get("/workspaces/{workspace_id}/stages", response_model=list[AdminStageStatus])
async def admin_list_stages(workspace_id: str, db: Session = Depends(get_db),
                            current_user: User = Depends(get_current_user)):
    _require_superadmin(current_user)
    ws = _workspace_or_404(db, workspace_id)
    rows = {c.stage: c for c in db.query(AIStageConfig).filter(AIStageConfig.workspace_id == ws.id).all()}
    out = []
    for key, st in ai_stages.AI_STAGES.items():
        c = rows.get(key)
        out.append(AdminStageStatus(
            stage=key, label=st.label, kind=st.kind,
            provider=(c.provider if c else None),
            model=(c.model if c else None),
            has_key=bool(c and c.api_key_enc),
            disabled=bool(c and c.disabled),
        ))
    return out


@admin_router.put("/workspaces/{workspace_id}/stages/{stage}", response_model=AdminStageStatus)
async def admin_set_stage(workspace_id: str, stage: str, data: StageConfigUpdate,
                          db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    _require_superadmin(current_user)
    ws = _workspace_or_404(db, workspace_id)
    st = _stage_or_404(stage)
    cfg = (db.query(AIStageConfig)
           .filter(AIStageConfig.workspace_id == ws.id, AIStageConfig.stage == stage).first())
    if cfg is None:
        cfg = AIStageConfig(workspace_id=ws.id, stage=stage, created_by_id=current_user.id)
        db.add(cfg)
    if data.provider is not None:
        cfg.provider = data.provider.strip() or None
    if data.model is not None:
        cfg.model = data.model.strip() or None
    if data.api_key is not None:
        val = data.api_key.strip()
        if val:
            _validate_or_422(cfg.provider or st.default_provider, val)
            cfg.api_key_enc = encrypt_secret(val)
        else:
            cfg.api_key_enc = None
    if data.disabled is not None:
        cfg.disabled = data.disabled
    db.commit(); db.refresh(cfg)
    return AdminStageStatus(stage=stage, label=st.label, kind=st.kind, provider=cfg.provider,
                            model=cfg.model, has_key=bool(cfg.api_key_enc), disabled=cfg.disabled)


@admin_router.delete("/workspaces/{workspace_id}/stages/{stage}", status_code=status.HTTP_204_NO_CONTENT)
async def admin_clear_stage(workspace_id: str, stage: str, db: Session = Depends(get_db),
                            current_user: User = Depends(get_current_user)):
    _require_superadmin(current_user)
    ws = _workspace_or_404(db, workspace_id)
    _stage_or_404(stage)
    cfg = (db.query(AIStageConfig)
           .filter(AIStageConfig.workspace_id == ws.id, AIStageConfig.stage == stage).first())
    if cfg is not None:
        db.delete(cfg); db.commit()
    return


# ── owner (workspace owner, self) ────────────────────────────────────────────────

@owner_router.get("", response_model=list[EffectiveStageStatus])
async def owner_list_stages(slug: str, db: Session = Depends(get_db),
                            current_user: User = Depends(get_current_user)):
    ws = _ws_owner_or_403(db, slug, current_user)
    overrides = {o.stage for o in db.query(AIStageOverride.stage)
                 .filter(AIStageOverride.workspace_id == ws.id).all()}
    disabled = {c.stage for c in db.query(AIStageConfig.stage)
                .filter(AIStageConfig.workspace_id == ws.id, AIStageConfig.disabled == True).all()}  # noqa: E712
    out = []
    for key, st in ai_stages.AI_STAGES.items():
        res = resolve_stage(db, ws.id, key)
        out.append(EffectiveStageStatus(
            stage=key, label=st.label, kind=st.kind, available=res.available, source=res.source,
            provider=res.provider, model=res.model,
            has_owner_override=(key in overrides), admin_disabled=(key in disabled), reason=res.reason,
        ))
    return out


@owner_router.put("/{stage}", response_model=EffectiveStageStatus)
async def owner_set_override(slug: str, stage: str, data: StageOverrideUpdate,
                             db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    ws = _ws_owner_or_403(db, slug, current_user)
    st = _stage_or_404(stage)
    # A hard-disabled stage can't be enabled by the owner.
    admin = (db.query(AIStageConfig)
             .filter(AIStageConfig.workspace_id == ws.id, AIStageConfig.stage == stage).first())
    if admin is not None and admin.disabled:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="This stage is disabled by the platform admin.")
    ov = (db.query(AIStageOverride)
          .filter(AIStageOverride.workspace_id == ws.id, AIStageOverride.stage == stage).first())
    if ov is None:
        ov = AIStageOverride(workspace_id=ws.id, stage=stage)
        db.add(ov)
    if data.provider is not None:
        ov.provider = data.provider.strip() or None
    if data.model is not None:
        ov.model = data.model.strip() or None
    if data.api_key is not None:
        val = data.api_key.strip()
        if val:
            _validate_or_422(ov.provider or st.default_provider, val)
            ov.api_key_enc = encrypt_secret(val)
        else:
            ov.api_key_enc = None
    db.commit()
    res = resolve_stage(db, ws.id, stage)
    return EffectiveStageStatus(stage=stage, label=st.label, kind=st.kind, available=res.available,
                                source=res.source, provider=res.provider, model=res.model,
                                has_owner_override=bool(ov.api_key_enc), admin_disabled=False, reason=res.reason)


@owner_router.delete("/{stage}", status_code=status.HTTP_204_NO_CONTENT)
async def owner_clear_override(slug: str, stage: str, db: Session = Depends(get_db),
                               current_user: User = Depends(get_current_user)):
    ws = _ws_owner_or_403(db, slug, current_user)
    _stage_or_404(stage)
    ov = (db.query(AIStageOverride)
          .filter(AIStageOverride.workspace_id == ws.id, AIStageOverride.stage == stage).first())
    if ov is not None:
        db.delete(ov); db.commit()
    return
