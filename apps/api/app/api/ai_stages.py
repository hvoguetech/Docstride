"""Per-provider AI config API — the backend for the admin + owner dashboards (epic #356).

Config is set per PROVIDER (anthropic / openai / onyx): a workspace configures each
provider's key once, and every AI stage on that provider inherits it. The per-stage
**model** defaults to the stage's registry default, but a platform admin can pin a
different model per stage (the "advanced" per-stage control) — the KEY still comes from
the provider slot, so pinning a model never needs a key. Resolution lives in
services/ai_stage_resolver.py.

Two routers:
  * ``admin_router``  — platform **superadmin**, cross-workspace (by workspace_id). Sets a
    provider key / disables a provider, and pins per-stage models / disables a stage.
  * ``owner_router``  — workspace **owner**, their workspace (by slug). Sets/clears a
    per-provider override key; reads the effective resolution.

Provider slots and per-stage rows both live in ai_stage_config / ai_stage_override: a slot
row carries ``stage == provider key``; a per-stage row carries ``stage == stage key``.
Keys are Fernet-encrypted, validated on save, never returned.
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
    ProviderConfigUpdate, ProviderOverrideUpdate, StageModelUpdate,
    AdminProviderStatus, EffectiveProviderStatus, StageBrief,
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


def _stage_or_404(stage: str):
    if not ai_stages.is_stage(stage):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Unknown AI stage {stage!r}")
    return ai_stages.get_stage(stage)


def _validate_or_422(provider: str, key: str) -> None:
    try:
        validate_provider_key(provider, key)
    except LLMKeyError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))


def _apply_provider_model(row, st, data: StageModelUpdate) -> None:
    """Mutate a per-stage override/config ``row`` from ``data``: optionally switch the PROVIDER and
    set a (LiteLLM-normalized) MODEL. Enforces that a non-Anthropic provider carries a routable
    model — the invariant :mod:`llm` relies on to route on the model id alone (no key stored here;
    it comes from the target provider's slot). Raises 422 on an invalid combination."""
    target = None
    if data.provider is not None:
        target = (data.provider.strip().lower() or None)
        if target is not None:
            if st.kind != "llm":
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                                    detail="Only LLM stages can switch provider.")
            if target not in ai_stages.LLM_PROVIDER_KEYS:
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                                    detail=f"{target!r} can't back an LLM stage.")
            row.provider = target
    eff = row.provider or st.default_provider
    if data.model is not None:
        row.model = ai_stages.normalize_model_id(eff, data.model.strip() or None)
    elif target is not None:
        # provider changed without a new model → reset it, so a stale cross-provider id can't leak.
        row.model = None
    if eff != "anthropic" and not row.model:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail=f"Select a model id for {eff} (e.g. gemini-1.5-pro, gpt-4o, "
                                   "or an openrouter/… id).")


def _rows(db: Session, ws_id) -> tuple[dict, dict]:
    admin = {r.stage: r for r in db.query(AIStageConfig).filter(AIStageConfig.workspace_id == ws_id).all()}
    owner = {r.stage: r for r in db.query(AIStageOverride).filter(AIStageOverride.workspace_id == ws_id).all()}
    return admin, owner


def _provider_meta(db: Session, ws_id, provider: str) -> dict:
    """Provider label/kinds + the per-stage breakdown with EFFECTIVE (resolved) models."""
    p = ai_stages.get_provider(provider)
    admin, owner = _rows(db, ws_id)
    briefs: list[StageBrief] = []
    for k in ai_stages.stages_for_provider(provider):
        st = ai_stages.get_stage(k)
        a_stage, a_slot = admin.get(k), admin.get(provider)
        o_stage, o_slot = owner.get(k), owner.get(provider)
        # Effective provider: a per-stage override can point the stage at another provider's slot.
        eff_provider = ((o_stage.provider if o_stage else None)
                        or (a_stage.provider if a_stage else None)
                        or st.default_provider)
        model = next((r.model for r in (o_stage, o_slot, a_stage, a_slot) if r and r.model),
                     st.default_model or None)
        briefs.append(StageBrief(
            stage=k, label=st.label, kind=st.kind, model=model,
            provider=eff_provider, on_other_provider=(eff_provider != st.default_provider),
            overridden=bool((a_stage and a_stage.model) or (o_stage and o_stage.model)),
            disabled=bool(a_stage and a_stage.disabled),
        ))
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
    return [{"id": str(w.id), "name": w.name, "slug": w.slug,
             "business_profile": w.business_profile} for w in rows]


@admin_router.get("/workspaces/{workspace_id}/providers", response_model=list[AdminProviderStatus])
async def admin_list_providers(workspace_id: str, db: Session = Depends(get_db),
                               current_user: User = Depends(get_current_user)):
    _require_superadmin(current_user)
    ws = _workspace_or_404(db, workspace_id)
    admin, _ = _rows(db, ws.id)
    out = []
    for provider in ai_stages.PROVIDER_KEYS:
        slot = admin.get(provider)
        out.append(AdminProviderStatus(
            **_provider_meta(db, ws.id, provider),
            has_key=bool(slot and slot.api_key_enc),
            disabled=bool(slot and slot.disabled),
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
    return AdminProviderStatus(**_provider_meta(db, ws.id, provider),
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


@admin_router.put("/workspaces/{workspace_id}/stages/{stage}", response_model=AdminProviderStatus)
async def admin_set_stage_model(workspace_id: str, stage: str, data: StageModelUpdate,
                                db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Pin a per-stage model and/or hard-disable just this stage. No key — the provider slot
    supplies it. Returns the refreshed provider view the stage belongs to."""
    _require_superadmin(current_user)
    ws = _workspace_or_404(db, workspace_id)
    st = _stage_or_404(stage)
    cfg = (db.query(AIStageConfig)
           .filter(AIStageConfig.workspace_id == ws.id, AIStageConfig.stage == stage).first())
    if cfg is None:
        cfg = AIStageConfig(workspace_id=ws.id, stage=stage, provider=st.default_provider,
                            created_by_id=current_user.id)
        db.add(cfg)
    # disable-only updates skip the provider/model invariant (a hard-disable never needs a model).
    if data.provider is not None or data.model is not None:
        _apply_provider_model(cfg, st, data)
    if data.disabled is not None:
        cfg.disabled = data.disabled
    db.commit()
    slot = (db.query(AIStageConfig)
            .filter(AIStageConfig.workspace_id == ws.id, AIStageConfig.stage == st.default_provider).first())
    return AdminProviderStatus(**_provider_meta(db, ws.id, st.default_provider),
                               has_key=bool(slot and slot.api_key_enc),
                               disabled=bool(slot and slot.disabled))


@admin_router.delete("/workspaces/{workspace_id}/stages/{stage}", status_code=status.HTTP_204_NO_CONTENT)
async def admin_clear_stage_model(workspace_id: str, stage: str, db: Session = Depends(get_db),
                                  current_user: User = Depends(get_current_user)):
    """Reset a stage to its provider default. If the stage row also holds a key (e.g. the
    onyx slot doubles as its stage), keep the key and just clear the model/disable."""
    _require_superadmin(current_user)
    ws = _workspace_or_404(db, workspace_id)
    _stage_or_404(stage)
    cfg = (db.query(AIStageConfig)
           .filter(AIStageConfig.workspace_id == ws.id, AIStageConfig.stage == stage).first())
    if cfg is not None:
        if cfg.api_key_enc:
            cfg.model = None; cfg.disabled = False; db.commit()
        else:
            db.delete(cfg); db.commit()
    return


# ── owner (workspace owner, self) ────────────────────────────────────────────────

def _effective_provider(db: Session, ws_id, provider: str) -> EffectiveProviderStatus:
    """Resolve the source/availability of a provider SLOT — every stage on the provider shares its
    slot key, so it's uniform for the slot."""
    override = (db.query(AIStageOverride)
                .filter(AIStageOverride.workspace_id == ws_id, AIStageOverride.stage == provider).first())
    admin = (db.query(AIStageConfig)
             .filter(AIStageConfig.workspace_id == ws_id, AIStageConfig.stage == provider).first())
    stages = ai_stages.stages_for_provider(provider)
    if stages:
        # A stage-backed provider resolves through the normal 3-tier precedence.
        res = resolve_stage(db, ws_id, stages[0])
        available, source, reason = res.available, res.source, res.reason
    else:
        # A pure key slot (google/openrouter today) has no default stage to resolve — availability
        # is simply "a key is present and the admin hasn't disabled it". Owners point stages here.
        if admin is not None and admin.disabled:
            available, source, reason = False, "disabled", "disabled by platform admin"
        elif override is not None and override.api_key_enc:
            available, source, reason = True, "owner", None
        elif admin is not None and admin.api_key_enc:
            available, source, reason = True, "admin", None
        else:
            available, source, reason = False, "none", "no key configured"
    return EffectiveProviderStatus(
        **_provider_meta(db, ws_id, provider),
        available=available, source=source,
        has_owner_override=bool(override and override.api_key_enc),
        admin_disabled=bool(admin and admin.disabled),
        reason=reason,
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


@owner_router.put("/stage/{stage}", response_model=EffectiveProviderStatus)
async def owner_set_stage_model(slug: str, stage: str, data: StageModelUpdate,
                                db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Switch the PROVIDER and/or pin the MODEL for a single stage (workspace owner). No key needed —
    the key comes from the target provider's slot, so switching never requires re-entering a key. The
    owner can't touch a stage, or move it onto a provider, the platform admin has hard-disabled."""
    ws = _ws_owner_or_403(db, slug, current_user)
    st = _stage_or_404(stage)
    ov = (db.query(AIStageOverride)
          .filter(AIStageOverride.workspace_id == ws.id, AIStageOverride.stage == stage).first())
    # The disable check must cover the EFFECTIVE provider the stage will run on (a switch target
    # beats the existing/registry default), so you can't sidestep an admin disable by moving slots.
    eff = ((data.provider.strip().lower() if data.provider else None)
           or (ov.provider if ov else None) or st.default_provider)
    admin_stage = (db.query(AIStageConfig)
                   .filter(AIStageConfig.workspace_id == ws.id, AIStageConfig.stage == stage).first())
    admin_slot = (db.query(AIStageConfig)
                  .filter(AIStageConfig.workspace_id == ws.id, AIStageConfig.stage == eff).first())
    if (admin_stage is not None and admin_stage.disabled) or (admin_slot is not None and admin_slot.disabled):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="This stage (or the target provider) is disabled by the platform admin.")
    if ov is None:
        ov = AIStageOverride(workspace_id=ws.id, stage=stage, provider=st.default_provider)
        db.add(ov)
    _apply_provider_model(ov, st, data)
    db.commit()
    return _effective_provider(db, ws.id, st.default_provider)


@owner_router.delete("/stage/{stage}", status_code=status.HTTP_204_NO_CONTENT)
async def owner_clear_stage_model(slug: str, stage: str, db: Session = Depends(get_db),
                                  current_user: User = Depends(get_current_user)):
    """Reset a stage's model back to the provider default (owner). Keeps any key the row carries."""
    ws = _ws_owner_or_403(db, slug, current_user)
    _stage_or_404(stage)
    ov = (db.query(AIStageOverride)
          .filter(AIStageOverride.workspace_id == ws.id, AIStageOverride.stage == stage).first())
    if ov is not None:
        if ov.api_key_enc:
            ov.model = None; db.commit()
        else:
            db.delete(ov); db.commit()
    return
