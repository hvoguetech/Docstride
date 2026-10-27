"""Migration router — Lovable → Vercel + own Supabase (spec v3, doc 06e914ee).

The front door for the migration feature. Connect creates a ``Migration`` row for a Lovable
GitHub repo and launches the read-only Detect run (streamed at the shared run SSE endpoint);
the UI then drives the stages. Human gates (Confirm access / Cutover / Go-live) are enforced
here — an agent may execute stages but a human releases the gates.

Runs are launched exactly like ``spec_studio._launch``: build an ``AgentRun`` with the
migration-family ``runtime`` + ``engine_input={"migration_id": ...}``, dispatch by id, return the
stream URL. No new streaming plumbing — the migration UI reuses ``GET /runs/{id}/stream``.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

import json

from ..core.crypto import decrypt_secret, encrypt_secret
from ..core.database import get_db
from ..middleware.auth import get_current_user_or_api_key
from ..models.migration import Migration
from ..models.user import User
from ..services import migration_engine  # noqa: F401 — registers MigrationDetectEngine on the port
from ..services import migration_provision  # noqa: F401 — registers MigrationProvisionEngine on the port
from ..services import migration_transfer  # noqa: F401 — registers MigrationTransferEngine on the port
from ..services import migration_codemod  # noqa: F401 — registers MigrationCodemodEngine on the port
from ..services import migration_deploy  # noqa: F401 — registers MigrationDeployEngine on the port
from ..core.actors import acts_as_agent
from .documents import get_repository_or_404

router = APIRouter()


class CreateMigrationRequest(BaseModel):
    owner: str
    repo: str
    source_repo: str                 # the Lovable app's GitHub repo: "owner/name" or a URL
    source_ref: str | None = None


class ConfirmAccessRequest(BaseModel):
    owner: str
    repo: str
    # Slice stub: how extraction access was granted. "oauth" (Connect Supabase) or "manual".
    method: str = "oauth"
    note: str | None = None


class TargetCredentialsRequest(BaseModel):
    owner: str
    repo: str
    vercel_token: str
    vercel_team_id: str | None = None
    # Situation B (create a managed Supabase project).
    supabase_mgmt_token: str | None = None
    supabase_org: str | None = None
    supabase_region: str | None = None
    db_pass: str | None = None


def _function_secret_names(m: Migration) -> list:
    """Names (not values) of the edge-function secrets already stored — for UI set/unset display."""
    if not m.target_secrets_enc:
        return []
    try:
        creds = json.loads(decrypt_secret(m.target_secrets_enc) or "{}")
        return sorted((creds.get("function_secrets") or {}).keys())
    except Exception:
        return []


def _migration_dict(m: Migration) -> dict:
    return {
        "id": str(m.id),
        "source_repo": m.source_repo,
        "source_ref": m.source_ref,
        "status": m.status,
        "current_stage": m.current_stage,
        "phase": m.phase,
        "detected": m.detected,
        "target": m.target,
        "has_target_secrets": bool(m.target_secrets_enc),
        "function_secrets_set": _function_secret_names(m),
        "stages": m.stages or {},
        "created_at": str(m.created_at) if m.created_at else None,
        "updated_at": str(m.updated_at) if m.updated_at else None,
    }


def _require_human(user: User) -> None:
    """Gate releases (Confirm access / Cutover / Go-live) are human-only — an agent may execute
    stages but a human takes accountability for releasing a gate (platform accountability model)."""
    if acts_as_agent(user):
        raise HTTPException(status_code=403, detail="This action requires a human, not an agent.")


def _launch_detect(db: Session, *, repository, migration: Migration, current_user: User) -> dict:
    """Open a ``migration_detect`` run for this migration and dispatch it by id through the port."""
    from ..models.agent_trace import AgentRun
    from ..services import agent_dispatcher

    run = AgentRun(
        agent_user_id=current_user.id,
        agent_name="migration-detect",
        repository_id=repository.id,
        workspace_id=repository.workspace_id,
        issue_id=None,
        runtime="migration_detect",
        engine_input={"migration_id": str(migration.id)},
        status="running",
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    migration.stages = {**(migration.stages or {}),
                        "detect": {"status": "running", "run_id": str(run.id)}}
    migration.status = "running"
    migration.current_stage = "detect"
    db.commit()

    agent_dispatcher.get_dispatcher().dispatch(str(run.id))
    return {"run_id": str(run.id), "status": run.status,
            "stream_url": f"/api/v1/runs/{run.id}/stream"}


@router.post("/migrations")
async def create_migration(
    body: CreateMigrationRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Connect: create a Migration for a Lovable repo + launch the Detect run."""
    repository = get_repository_or_404(body.owner, body.repo, db, current_user)
    migration = Migration(
        repository_id=repository.id,
        workspace_id=repository.workspace_id,
        created_by_id=current_user.id,
        source_repo=body.source_repo.strip(),
        source_ref=body.source_ref,
        status="created",
        current_stage="connect",
        stages={},
    )
    db.add(migration)
    db.commit()
    db.refresh(migration)

    launched = _launch_detect(db, repository=repository, migration=migration, current_user=current_user)
    db.refresh(migration)
    return {
        "migration": _migration_dict(migration),
        "migration_url": f"/{body.owner}/{body.repo}/migrate/{migration.id}",
        **launched,
    }


@router.get("/migrations")
async def list_migrations(
    owner: str,
    repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """List migrations scoped to this atlas repo (most recent first)."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    rows = (
        db.query(Migration)
        .filter(Migration.repository_id == repository.id)
        .order_by(Migration.created_at.desc())
        .all()
    )
    return {"migrations": [_migration_dict(m) for m in rows]}


def _get_or_404(db: Session, migration_id: str) -> Migration:
    m = db.query(Migration).filter(Migration.id == migration_id).first()
    if m is None:
        raise HTTPException(status_code=404, detail="migration not found")
    return m


@router.get("/migrations/{migration_id}")
async def get_migration(
    migration_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    return _migration_dict(_get_or_404(db, migration_id))


@router.post("/migrations/{migration_id}/redetect")
async def redetect(
    migration_id: str,
    owner: str,
    repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Re-run Detect (idempotent — the engine overwrites the detect stage artifacts)."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    migration = _get_or_404(db, migration_id)
    launched = _launch_detect(db, repository=repository, migration=migration, current_user=current_user)
    db.refresh(migration)
    return {"migration": _migration_dict(migration), **launched}


@router.post("/migrations/{migration_id}/confirm-access")
async def confirm_access(
    migration_id: str,
    body: ConfirmAccessRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Human gate: release the Detect credential/access gate (Situation B). Records how access
    was granted and unblocks the migration so it can proceed to Plan."""
    _require_human(current_user)
    migration = _get_or_404(db, migration_id)
    if migration.status == "blocked":
        migration.status = "running"
    migration.stages = {
        **(migration.stages or {}),
        "detect": {
            **(migration.stages or {}).get("detect", {}),
            "access": {"granted": True, "method": body.method,
                       "by": str(current_user.id), "note": body.note},
        },
    }
    db.commit()
    db.refresh(migration)
    return _migration_dict(migration)


@router.post("/migrations/{migration_id}/target-credentials")
async def set_target_credentials(
    migration_id: str,
    body: TargetCredentialsRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Human: store the target-side tokens (Vercel, optional Supabase Management) encrypted.
    Never returned by the API — decrypted only at Provision execution time (NFR-4)."""
    _require_human(current_user)
    migration = _get_or_404(db, migration_id)
    creds = {k: v for k, v in {
        "vercel_token": body.vercel_token,
        "vercel_team_id": body.vercel_team_id,
        "supabase_mgmt_token": body.supabase_mgmt_token,
        "supabase_org": body.supabase_org,
        "supabase_region": body.supabase_region,
        "db_pass": body.db_pass,
    }.items() if v}
    migration.target_secrets_enc = encrypt_secret(json.dumps(creds))
    db.commit()
    db.refresh(migration)
    return _migration_dict(migration)


def _launch_provision(db: Session, *, repository, migration: Migration, current_user: User) -> dict:
    """Open a ``migration_provision`` run and dispatch it by id through the port."""
    from ..models.agent_trace import AgentRun
    from ..services import agent_dispatcher

    run = AgentRun(
        agent_user_id=current_user.id,
        agent_name="migration-provision",
        repository_id=repository.id,
        workspace_id=repository.workspace_id,
        issue_id=None,
        runtime="migration_provision",
        engine_input={"migration_id": str(migration.id)},
        status="running",
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    migration.stages = {**(migration.stages or {}),
                        "provision": {"status": "running", "run_id": str(run.id)}}
    migration.status = "running"
    migration.current_stage = "provision"
    db.commit()

    agent_dispatcher.get_dispatcher().dispatch(str(run.id))
    return {"run_id": str(run.id), "status": run.status,
            "stream_url": f"/api/v1/runs/{run.id}/stream"}


@router.post("/migrations/{migration_id}/provision")
async def provision(
    migration_id: str,
    owner: str,
    repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Launch Provision — create the Vercel project + record the Supabase target (API-only)."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    migration = _get_or_404(db, migration_id)
    if not migration.target_secrets_enc:
        raise HTTPException(status_code=400,
                            detail="Set target credentials (a Vercel token) before provisioning.")
    launched = _launch_provision(db, repository=repository, migration=migration, current_user=current_user)
    db.refresh(migration)
    return {"migration": _migration_dict(migration), **launched}


def _launch_transfer(db: Session, *, repository, migration: Migration, current_user: User) -> dict:
    """Open a ``migration_transfer`` run (clone in a VM + apply schema) and dispatch it by id."""
    from ..models.agent_trace import AgentRun
    from ..services import agent_dispatcher

    run = AgentRun(
        agent_user_id=current_user.id,
        agent_name="migration-transfer",
        repository_id=repository.id,
        workspace_id=repository.workspace_id,
        issue_id=None,
        runtime="migration_transfer",
        engine_input={"migration_id": str(migration.id)},
        status="running",
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    migration.stages = {**(migration.stages or {}),
                        "transfer": {"status": "running", "run_id": str(run.id)}}
    migration.status = "running"
    migration.current_stage = "transfer"
    db.commit()

    agent_dispatcher.get_dispatcher().dispatch(str(run.id))
    return {"run_id": str(run.id), "status": run.status,
            "stream_url": f"/api/v1/runs/{run.id}/stream"}


class FunctionSecretsRequest(BaseModel):
    owner: str
    repo: str
    secrets: dict[str, str]  # {NAME: VALUE} — the edge-function secret values (never in the repo)


@router.post("/migrations/{migration_id}/function-secrets")
async def set_function_secrets(
    migration_id: str,
    body: FunctionSecretsRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Human: store edge-function secret VALUES (encrypted, merged into target_secrets_enc) so
    Transfer can `supabase secrets set` them on the target. Never returned by the API."""
    _require_human(current_user)
    migration = _get_or_404(db, migration_id)
    creds: dict = {}
    if migration.target_secrets_enc:
        try:
            creds = json.loads(decrypt_secret(migration.target_secrets_enc) or "{}")
        except Exception:
            creds = {}
    fx = dict(creds.get("function_secrets") or {})
    fx.update({k: v for k, v in (body.secrets or {}).items() if v})
    creds["function_secrets"] = fx
    migration.target_secrets_enc = encrypt_secret(json.dumps(creds))
    db.commit()
    db.refresh(migration)
    return _migration_dict(migration)


@router.post("/migrations/{migration_id}/transfer")
async def transfer(
    migration_id: str,
    owner: str,
    repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Launch Transfer — clone the repo in a VM and apply the schema to the target Supabase project."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    migration = _get_or_404(db, migration_id)
    launched = _launch_transfer(db, repository=repository, migration=migration, current_user=current_user)
    db.refresh(migration)
    return {"migration": _migration_dict(migration), **launched}


def _launch_run(db: Session, *, repository, migration: Migration, current_user: User,
                runtime: str, agent_name: str, stage: str, extra: dict | None = None) -> dict:
    """Open a migration-family run for ``runtime`` and dispatch it by id through the port."""
    from ..models.agent_trace import AgentRun
    from ..services import agent_dispatcher

    run = AgentRun(
        agent_user_id=current_user.id,
        agent_name=agent_name,
        repository_id=repository.id,
        workspace_id=repository.workspace_id,
        issue_id=None,
        runtime=runtime,
        engine_input={"migration_id": str(migration.id), **(extra or {})},
        status="running",
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    migration.stages = {**(migration.stages or {}), stage: {"status": "running", "run_id": str(run.id)}}
    migration.status = "running"
    migration.current_stage = stage
    db.commit()

    agent_dispatcher.get_dispatcher().dispatch(str(run.id))
    return {"run_id": str(run.id), "status": run.status,
            "stream_url": f"/api/v1/runs/{run.id}/stream"}


@router.post("/migrations/{migration_id}/codemod")
async def codemod(
    migration_id: str,
    owner: str,
    repo: str,
    apply_mode: str = "guided",
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Launch Codemod — produce the repoint change-set for the target (Vercel env vars / vercel.json
    rewrite / client.ts edit). ``apply_mode`` (default ``guided``) hands you the exact changes to
    apply YOURSELF and touches nothing; ``assisted`` applies them (sets Vercel env vars, or rewrites
    + pushes the review branch ``ros/migrate`` — no force-clobber). Requires a provisioned target."""
    if apply_mode not in ("guided", "assisted"):
        raise HTTPException(status_code=422, detail="apply_mode must be 'guided' or 'assisted'")
    repository = get_repository_or_404(owner, repo, db, current_user)
    migration = _get_or_404(db, migration_id)
    if not (migration.target or {}).get("vercel_project_id"):
        raise HTTPException(status_code=400, detail="Run Provision before Codemod (no target yet).")
    launched = _launch_run(db, repository=repository, migration=migration, current_user=current_user,
                           runtime="migration_codemod", agent_name="migration-codemod", stage="codemod",
                           extra={"apply_mode": apply_mode})
    db.refresh(migration)
    return {"migration": _migration_dict(migration), **launched}


@router.post("/migrations/{migration_id}/deploy")
async def deploy(
    migration_id: str,
    owner: str,
    repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Launch Deploy — `vercel deploy` the Codemod'd app to a PREVIEW deployment in a VM + smoke it.
    Go-live (production) is a separate human-gated CTA."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    migration = _get_or_404(db, migration_id)
    if (migration.stages or {}).get("codemod", {}).get("status") != "done":
        raise HTTPException(status_code=400, detail="Run Codemod before Deploy.")
    launched = _launch_run(db, repository=repository, migration=migration, current_user=current_user,
                           runtime="migration_deploy", agent_name="migration-deploy", stage="deploy")
    db.refresh(migration)
    return {"migration": _migration_dict(migration), **launched}


@router.post("/migrations/{migration_id}/go-live")
async def go_live(
    migration_id: str,
    owner: str,
    repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Human gate: promote to PRODUCTION (`vercel deploy --prod`). A human takes go-live accountability."""
    _require_human(current_user)
    repository = get_repository_or_404(owner, repo, db, current_user)
    migration = _get_or_404(db, migration_id)
    if (migration.stages or {}).get("deploy", {}).get("status") != "done":
        raise HTTPException(status_code=400, detail="Run a preview Deploy (and smoke-test it) before go-live.")
    launched = _launch_run(db, repository=repository, migration=migration, current_user=current_user,
                           runtime="migration_deploy", agent_name="migration-golive", stage="deploy",
                           extra={"production": True})
    db.refresh(migration)
    return {"migration": _migration_dict(migration), **launched}


@router.post("/migrations/{migration_id}/rollback")
async def rollback(
    migration_id: str,
    owner: str,
    repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Human gate: record a rollback decision — we don't promote; the previous production alias
    stays live (use Vercel's instant rollback for an already-live alias)."""
    _require_human(current_user)
    migration = _get_or_404(db, migration_id)
    migration.stages = {
        **(migration.stages or {}),
        "deploy": {**(migration.stages or {}).get("deploy", {}),
                   "rolled_back": True, "rolled_back_by": str(current_user.id)},
    }
    migration.status = "running"
    db.commit()
    db.refresh(migration)
    return _migration_dict(migration)
