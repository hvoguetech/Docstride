"""Workspace API routes."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from sqlalchemy import func as sa_func

from sqlalchemy import or_

from ..core.config import settings
from ..core.database import get_db
from ..middleware.auth import get_current_user
from ..models.user import User
from ..models.workspace import Workspace
from ..models.repository import Repository
from ..rbac.enforcer import get_user_roles, get_user_workspace_slugs
from ..core.crypto import encrypt_secret, decrypt_secret
from ..services.object_store import make_s3_blob_store
from ..schemas.workspace import (
    WorkspaceCreate,
    WorkspaceUpdate,
    WorkspaceResponse,
    WorkspaceListResponse,
)

router = APIRouter()


@router.get("", response_model=WorkspaceListResponse)
async def list_workspaces(
    skip: int = 0,
    limit: int = 50,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List workspaces the current user owns or is a member of."""
    # Scope by ownership OR membership: a user who auto-joined their domain workspace
    # as a member (not its owner) must still see it. Without the membership clause,
    # only the first user from a domain (the owner) ever saw any workspace.
    conditions = [Workspace.owner_id == current_user.id]
    member_slugs = get_user_workspace_slugs(current_user.username)
    if member_slugs:
        conditions.append(Workspace.slug.in_(member_slugs))
    # Also include workspaces where the user is a SUPPORT CLIENT (they get a
    # portal-only view there) — so the switcher shows their own + client workspaces.
    from ..services.support_access import workspace_ids_user_is_client_of
    client_ws_ids = workspace_ids_user_is_client_of(db, current_user)
    if client_ws_ids:
        conditions.append(Workspace.id.in_(client_ws_ids))
    query = db.query(Workspace).filter(or_(*conditions))

    total = query.count()
    workspaces = query.order_by(Workspace.created_at.desc()).offset(skip).limit(limit).all()

    from ..core.access import can_place_projects

    def _row(ws):
        r = WorkspaceResponse.from_orm(ws)
        r.can_add_projects = can_place_projects(db, ws, current_user)
        return r

    return WorkspaceListResponse(
        workspaces=[_row(ws) for ws in workspaces],
        total=total,
        skip=skip,
        limit=limit,
    )


@router.post("", response_model=WorkspaceResponse, status_code=status.HTTP_201_CREATED)
async def create_workspace(
    workspace_data: WorkspaceCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a new workspace."""
    # Check if workspace name already exists
    existing_name = db.query(Workspace).filter(
        Workspace.name == workspace_data.name
    ).first()
    if existing_name:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Workspace with this name already exists",
        )

    # Check if workspace slug already exists
    existing_slug = db.query(Workspace).filter(
        Workspace.slug == workspace_data.slug
    ).first()
    if existing_slug:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Workspace with this slug already exists",
        )

    workspace = Workspace(
        **workspace_data.dict(),
        owner_id=current_user.id,
    )
    db.add(workspace)
    db.commit()
    db.refresh(workspace)
    # Every workspace starts with a default track (docs/agent-loop-plan.md): implement → review.
    from ..services.phases import ensure_default_track
    ensure_default_track(db, workspace.id)
    db.commit()

    # Seed the per-workspace editable role policies and grant the creator the
    # owner role so the workspace is manageable from the start.
    from ..rbac.enforcer import seed_workspace_roles, assign_role
    seed_workspace_roles(workspace.slug)
    assign_role(current_user.username, "owner", workspace.slug)  # dual-writes the FGA owner tuple
    # Seed the FGA humanness gate for this workspace (best-effort; no-op while FGA is off).
    try:
        from ..rbac import fga
        fga.seed_workspace_human(workspace.slug)
    except Exception:
        pass

    # Seed the product's must-have agent skills so a new workspace is agent-ready from the
    # start (agent loop, accountability, specs/ACs, context, PR/commit linking, code search,
    # run lifecycle, work management, releases). Idempotent and best-effort — a failure here
    # must not block workspace creation; an owner can always re-run POST .../skills/install-defaults.
    try:
        from ..services import must_have_skills
        from .skills import _refresh_bundle_best_effort
        must_have_skills.install(db, workspace, created_by_id=current_user.id)
        # Materialize the skills tarball the agent sandbox extracts at boot. No-op if the
        # workspace has no object storage configured yet (the owner can refresh later).
        _refresh_bundle_best_effort(workspace, db)
    except Exception:
        pass

    # Provision this workspace's Onyx project (document set named after it), off the
    # request path. Best-effort/fail-open: no broker or Onyx disabled → no-op.
    if settings.ONYX_AUTO_INDEX_DOCS:
        try:
            from ..tasks.onyx_tasks import onyx_ensure_workspace_project
            onyx_ensure_workspace_project.delay(str(workspace.id))
        except Exception:
            pass

    return WorkspaceResponse.from_orm(workspace)


@router.get("/{slug}", response_model=WorkspaceResponse)
async def get_workspace(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get a workspace by slug, including repository count."""
    workspace = db.query(Workspace).filter(Workspace.slug == slug).first()

    if not workspace:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workspace not found",
        )

    # Access: owner OR any member (has a role in this workspace).
    if workspace.owner_id != current_user.id and not get_user_roles(current_user.username, workspace.slug):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied",
        )

    return WorkspaceResponse.from_orm(workspace)


@router.patch("/{slug}", response_model=WorkspaceResponse)
async def update_workspace(
    slug: str,
    workspace_data: WorkspaceUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update a workspace."""
    workspace = db.query(Workspace).filter(Workspace.slug == slug).first()

    if not workspace:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workspace not found",
        )

    # Check permissions
    if workspace.owner_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only workspace owner can update",
        )

    # Update fields
    update_data = workspace_data.dict(exclude_unset=True)
    for field, value in update_data.items():
        setattr(workspace, field, value)

    db.commit()
    db.refresh(workspace)

    return WorkspaceResponse.from_orm(workspace)


@router.get("/{slug}/slack")
async def get_slack_settings(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get Slack integration settings for a workspace."""
    workspace = db.query(Workspace).filter(Workspace.slug == slug).first()
    if not workspace:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    if workspace.owner_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    return {
        "webhook_url": workspace.slack_webhook_url or "",
        "channel": workspace.slack_channel or "",
        "enabled": workspace.notifications_enabled if workspace.notifications_enabled is not None else True,
    }


@router.patch("/{slug}/slack")
async def update_slack_settings(
    slug: str,
    data: dict,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update Slack integration settings for a workspace."""
    workspace = db.query(Workspace).filter(Workspace.slug == slug).first()
    if not workspace:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    if workspace.owner_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    if "webhook_url" in data:
        workspace.slack_webhook_url = data["webhook_url"]
    if "channel" in data:
        workspace.slack_channel = data["channel"]
    if "enabled" in data:
        workspace.notifications_enabled = data["enabled"]
    db.commit()
    return {"status": "updated"}


@router.post("/{slug}/slack/test")
async def test_slack(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Send a test notification to the configured Slack webhook."""
    workspace = db.query(Workspace).filter(Workspace.slug == slug).first()
    if not workspace:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    if workspace.owner_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    if not workspace.slack_webhook_url:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No Slack webhook URL configured")

    from ..services.notifications import send_slack_notification
    await send_slack_notification(
        workspace.slack_webhook_url,
        "Test notification from Ramanaos!",
        workspace.slack_channel,
    )
    return {"status": "sent"}


# ── Agent Webhook Settings ──────────────────────────────────────────


@router.get("/{slug}/agent-webhook")
async def get_agent_webhook_settings(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get the agent webhook configuration for this workspace."""
    workspace = db.query(Workspace).filter(Workspace.slug == slug).first()
    if not workspace:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    if workspace.owner_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    return {
        "webhook_url": workspace.agent_webhook_url,
        "has_secret": bool(workspace.agent_webhook_secret),
    }


@router.patch("/{slug}/agent-webhook")
async def update_agent_webhook_settings(
    slug: str,
    webhook_url: str = None,
    webhook_secret: str = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Configure the agent webhook URL and optional secret for HMAC signing."""
    workspace = db.query(Workspace).filter(Workspace.slug == slug).first()
    if not workspace:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    if workspace.owner_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    if webhook_url is not None:
        workspace.agent_webhook_url = webhook_url
    if webhook_secret is not None:
        workspace.agent_webhook_secret = webhook_secret

    db.commit()
    return {
        "webhook_url": workspace.agent_webhook_url,
        "has_secret": bool(workspace.agent_webhook_secret),
    }


@router.post("/{slug}/agent-webhook/test")
async def test_agent_webhook(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Send a test payload to the configured agent webhook."""
    workspace = db.query(Workspace).filter(Workspace.slug == slug).first()
    if not workspace:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    if workspace.owner_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    if not workspace.agent_webhook_url:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No agent webhook URL configured")

    from ..services.agent_dispatch import dispatch_to_agent
    result = await dispatch_to_agent(
        webhook_url=workspace.agent_webhook_url,
        bead_id="test-bead-001",
        section_title="Test Section — Webhook Connectivity Check",
        context_url="/api/repos/test/test/agent/context?issue_number=0",
        acceptance_criteria=[{"id": "test-ac", "description": "Verify webhook connectivity", "status": "not_met"}],
        webhook_secret=workspace.agent_webhook_secret,
    )
    return result


# ── Object Storage: bring-your-own S3 for artifacts (owner only) ────────────────

def _ws_owner_or_403(slug: str, db: Session, current_user: User) -> Workspace:
    ws = db.query(Workspace).filter(Workspace.slug == slug).first()
    if not ws:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    if ws.owner_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the workspace owner can manage storage")
    return ws


@router.get("/{slug}/storage")
async def get_storage_settings(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Workspace object-storage config (owner only). Never returns the secret key — only a flag."""
    ws = _ws_owner_or_403(slug, db, current_user)
    return {
        "endpoint_url": ws.s3_endpoint_url or "",
        "region": ws.s3_region or "",
        "bucket": ws.s3_bucket or "",
        "access_key_id": ws.s3_access_key_id or "",
        "use_ssl": ws.s3_use_ssl if ws.s3_use_ssl is not None else True,
        "has_secret": bool(ws.s3_secret_access_key_enc),
        "configured": bool(ws.s3_endpoint_url and ws.s3_bucket and ws.s3_access_key_id and ws.s3_secret_access_key_enc),
    }


@router.patch("/{slug}/storage")
async def update_storage_settings(
    slug: str,
    data: dict,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Set/clear the workspace's BYO S3 config (owner only). Secret is encrypted at rest; omit
    secret_access_key to keep the existing one, or send empty to clear. Affects NEW artifact
    uploads/downloads; files already in the previous bucket stay there."""
    ws = _ws_owner_or_403(slug, db, current_user)
    if "endpoint_url" in data:
        ws.s3_endpoint_url = (data["endpoint_url"] or "").strip() or None
    if "region" in data:
        ws.s3_region = (data["region"] or "").strip() or None
    if "bucket" in data:
        ws.s3_bucket = (data["bucket"] or "").strip() or None
    if "access_key_id" in data:
        ws.s3_access_key_id = (data["access_key_id"] or "").strip() or None
    if "use_ssl" in data:
        ws.s3_use_ssl = bool(data["use_ssl"])
    if "secret_access_key" in data:
        sk = (data["secret_access_key"] or "").strip()
        ws.s3_secret_access_key_enc = encrypt_secret(sk) if sk else None
    db.commit()
    return {
        "status": "updated",
        "has_secret": bool(ws.s3_secret_access_key_enc),
        "configured": bool(ws.s3_endpoint_url and ws.s3_bucket and ws.s3_access_key_id and ws.s3_secret_access_key_enc),
    }


@router.post("/{slug}/storage/test")
async def test_storage(
    slug: str,
    data: dict,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Verify connectivity to the workspace's S3 (owner only). Uses request-body values
    (incl. secret_access_key) when provided, else the saved config."""
    ws = _ws_owner_or_403(slug, db, current_user)
    endpoint = (data.get("endpoint_url") or ws.s3_endpoint_url or "").strip()
    bucket = (data.get("bucket") or ws.s3_bucket or "").strip()
    access_key = (data.get("access_key_id") or ws.s3_access_key_id or "").strip()
    region = (data.get("region") or ws.s3_region or "") or None
    use_ssl = data.get("use_ssl") if "use_ssl" in data else ws.s3_use_ssl
    secret = (data.get("secret_access_key") or "").strip() or decrypt_secret(ws.s3_secret_access_key_enc)
    if not (endpoint and bucket and access_key and secret):
        return {"ok": False, "detail": "Provide an endpoint, bucket, access key, and secret key."}
    try:
        store = make_s3_blob_store(
            endpoint=endpoint, access_key=access_key, secret_key=secret, bucket=bucket,
            region=region, use_ssl=use_ssl, ensure_bucket=False,
        )
        exists = store.driver.client.bucket_exists(store.driver.bucket)
        return {"ok": True, "bucket_exists": bool(exists),
                "detail": "Connected." if exists else "Connected, but the bucket was not found."}
    except Exception as e:
        return {"ok": False, "detail": str(e)[:300]}


@router.get("/{slug}/onyx")
async def get_onyx_status(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """KnowledgeHub (Onyx) status + this workspace's project name (owner only)."""
    ws = _ws_owner_or_403(slug, db, current_user)
    from ..services import onyx
    return {
        "enabled": onyx.is_enabled(),
        "project": onyx.workspace_project_name(ws),
        "auto_index": settings.ONYX_AUTO_INDEX_DOCS,
    }


@router.post("/{slug}/onyx/reindex")
async def reindex_onyx(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Ensure the workspace's Onyx project exists and (re)index all its documents/specs.
    Runs synchronously and returns counts (owner only)."""
    ws = _ws_owner_or_403(slug, db, current_user)
    from ..services import onyx
    if not onyx.is_enabled():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="KnowledgeHub (Onyx) is not configured (set ONYX_API_KEY).")
    from ..services.onyx_indexing import index_workspace
    return index_workspace(db, ws.id)


@router.post("/{slug}/graph/reindex")
async def reindex_graph(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """(Re)index this workspace's docs/specs into the Semantica knowledge graph — full pass (structural
    spine + LLM term glossary). Runs async on the worker (a full pass can take a while); owner only (atlas
    #635). The graph is a derived read-model over Postgres, so nothing is written back to app data."""
    ws = _ws_owner_or_403(slug, db, current_user)
    if not (settings.SEMANTICA_INGEST_ENABLED and settings.GRAPH_SVC_URL):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="Knowledge graph is not configured (SEMANTICA_INGEST_ENABLED + GRAPH_SVC_URL).")
    from ..celery_app import celery
    celery.send_task("semantica.reindex_workspace",
                     kwargs={"workspace_id": str(ws.id), "with_terms": True, "force": True})
    return {"status": "queued", "workspace_id": str(ws.id)}


@router.delete("/{slug}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_workspace(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a workspace."""
    workspace = db.query(Workspace).filter(Workspace.slug == slug).first()

    if not workspace:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workspace not found",
        )

    # Check permissions
    if workspace.owner_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only workspace owner can delete",
        )

    db.delete(workspace)
    db.commit()

    return
