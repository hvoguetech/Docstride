"""External-tracker sync API (atlas #412) — the request-side wiring.

Two routers:
- ``ws_router`` (``/workspaces/{slug}/sync``) — owner-gated config: connect a Linear account,
  discover teams/states, and CRUD the per-repo ``ProjectSyncMapping``. Plus a manual push.
- ``webhook_router`` (``/sync/webhook``) — the PUBLIC inbound endpoint providers call. It's
  unauthenticated by JWT (the provider can't send one); trust comes from the HMAC signature
  verified against the platform webhook secret.

This module also registers the OUTBOUND trigger: it subscribes to issue-mutation events on
the in-process ``event_bus`` and enqueues ``sync.push_issue`` (gated by TRACKER_SYNC_ENABLED,
best-effort so it never slows or breaks the emitting request).
"""

from __future__ import annotations

import json
import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..core.access import ensure_repo_access
from ..core.config import settings
from ..core.crypto import encrypt_secret
from ..core.database import get_db
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..models.issue import Issue
from ..models.repository import Repository
from ..models.sync_integration import (
    IssueSyncLink,
    ProjectSyncMapping,
    WorkspaceLinearConnection,
    SYNC_PROVIDERS,
    MAPPING_DIRECTIONS,
    AUTO_CLOSE_POLICIES,
)
from ..models.user import User
from ..models.workspace import Workspace
from ..services.event_bus import event_bus
from ..services.sync import engine, registry

logger = logging.getLogger(__name__)

ws_router = APIRouter()
webhook_router = APIRouter()
repo_router = APIRouter()   # /repos/{owner}/{repo}/sync — the repo-bound doc surfaces (spec-questions panel)


# ── helpers ─────────────────────────────────────────────────────────────────────────────
def _workspace(slug: str, db: Session, current_user: User) -> Workspace:
    from .workspace_scoped import get_workspace_or_404
    return get_workspace_or_404(slug, db, current_user)


def _require_owner(workspace: Workspace, user: User) -> None:
    """Connecting a tracker + editing sync mappings is a governance act — workspace owner
    (or a platform superadmin) only."""
    if getattr(user, "is_superadmin", False):
        return
    if getattr(workspace, "owner_id", None) != user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Workspace owner only")


def _repo_in_workspace(db: Session, workspace: Workspace, repository_id) -> Repository:
    repo = (db.query(Repository)
            .filter(Repository.id == repository_id,
                    Repository.workspace_id == workspace.id).first())
    if not repo:
        raise HTTPException(status_code=404, detail="Repository not found in this workspace")
    return repo


def _mapping_dict(m: ProjectSyncMapping) -> dict:
    return {
        "id": str(m.id), "repository_id": str(m.repository_id), "provider": m.provider,
        "external_project_id": m.external_project_id, "external_project_name": m.external_project_name,
        "status_map": m.status_map or {}, "priority_map": m.priority_map or {},
        "label_map": m.label_map or {}, "direction": m.direction,
        "auto_close_policy": m.auto_close_policy, "enabled": m.enabled,
    }


# ── connection (Linear) ──────────────────────────────────────────────────────────────────
class ConnectBody(BaseModel):
    api_key: str          # a Linear personal API key ("lin_api_...") or OAuth access token
    bearer: bool = False  # True if api_key is an OAuth access token


@ws_router.get("/status")
async def sync_status(slug: str, db: Session = Depends(get_db),
                      current_user: User = Depends(get_current_user)):
    """Whether a tracker is connected + the mappings on this workspace (member-readable)."""
    workspace = _workspace(slug, db, current_user)
    conn = (db.query(WorkspaceLinearConnection)
            .filter(WorkspaceLinearConnection.workspace_id == workspace.id).first())
    mappings = (db.query(ProjectSyncMapping)
                .filter(ProjectSyncMapping.workspace_id == workspace.id).all())
    return {
        "linear": {
            "connected": bool(conn),
            "org_id": conn.linear_org_id if conn else None,
            "org_name": conn.linear_org_name if conn else None,
        },
        "mappings": [_mapping_dict(m) for m in mappings],
        "sync_enabled": settings.TRACKER_SYNC_ENABLED,
    }


@ws_router.post("/linear/connect")
async def linear_connect(slug: str, body: ConnectBody, db: Session = Depends(get_db),
                         current_user: User = Depends(get_current_user)):
    """Store a Linear credential for this workspace after confirming it works."""
    workspace = _workspace(slug, db, current_user)
    _require_owner(workspace, current_user)

    provider = registry.get_provider("linear")
    from ..services.sync.linear import LinearConn
    try:
        org_id, org_name = provider.validate_connection(
            LinearConn(token=body.api_key, bearer=body.bearer))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Could not validate Linear token: {exc}")

    conn = (db.query(WorkspaceLinearConnection)
            .filter(WorkspaceLinearConnection.workspace_id == workspace.id).first())
    if not conn:
        conn = WorkspaceLinearConnection(workspace_id=workspace.id)
        db.add(conn)
    conn.access_token_enc = encrypt_secret(body.api_key)
    conn.linear_org_id = org_id
    conn.linear_org_name = org_name
    conn.connected_by_id = current_user.id
    db.commit()
    return {"connected": True, "org_id": org_id, "org_name": org_name}


@ws_router.delete("/linear/connect")
async def linear_disconnect(slug: str, db: Session = Depends(get_db),
                            current_user: User = Depends(get_current_user)):
    workspace = _workspace(slug, db, current_user)
    _require_owner(workspace, current_user)
    conn = (db.query(WorkspaceLinearConnection)
            .filter(WorkspaceLinearConnection.workspace_id == workspace.id).first())
    if conn:
        db.delete(conn)
        db.commit()
    return {"connected": False}


@ws_router.get("/linear/projects")
async def linear_projects(slug: str, db: Session = Depends(get_db),
                          current_user: User = Depends(get_current_user)):
    """List Linear teams (the mapping UI's project picker)."""
    workspace = _workspace(slug, db, current_user)
    _require_owner(workspace, current_user)
    conn = engine.connection_for(db, workspace.id, "linear")
    if not conn:
        raise HTTPException(status_code=400, detail="Linear not connected")
    provider = registry.get_provider("linear")
    try:
        projects = provider.list_projects(conn)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Linear API error: {exc}")
    return {"projects": [{"id": p.id, "name": p.name, "key": p.key} for p in projects]}


@ws_router.get("/linear/projects/{project_id}/states")
async def linear_states(slug: str, project_id: str, db: Session = Depends(get_db),
                        current_user: User = Depends(get_current_user)):
    """List one team's workflow states (to build ``status_map``)."""
    workspace = _workspace(slug, db, current_user)
    _require_owner(workspace, current_user)
    conn = engine.connection_for(db, workspace.id, "linear")
    if not conn:
        raise HTTPException(status_code=400, detail="Linear not connected")
    provider = registry.get_provider("linear")
    try:
        states = provider.list_states(conn, project_id)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Linear API error: {exc}")
    return {"states": [{"id": s.id, "name": s.name, "type": s.type} for s in states]}


# ── mappings CRUD ─────────────────────────────────────────────────────────────────────────
class MappingBody(BaseModel):
    repository_id: str
    provider: str = "linear"
    external_project_id: str
    external_project_name: Optional[str] = None
    status_map: Optional[dict] = None
    priority_map: Optional[dict] = None
    label_map: Optional[dict] = None
    direction: str = "both"
    auto_close_policy: str = "human_gated"
    enabled: bool = True


def _validate_mapping_body(body: MappingBody) -> None:
    if body.provider not in SYNC_PROVIDERS:
        raise HTTPException(status_code=422, detail=f"provider must be one of {SYNC_PROVIDERS}")
    if body.direction not in MAPPING_DIRECTIONS:
        raise HTTPException(status_code=422, detail=f"direction must be one of {MAPPING_DIRECTIONS}")
    if body.auto_close_policy not in AUTO_CLOSE_POLICIES:
        raise HTTPException(status_code=422, detail=f"auto_close_policy must be one of {AUTO_CLOSE_POLICIES}")


@ws_router.get("/mappings")
async def list_mappings(slug: str, db: Session = Depends(get_db),
                        current_user: User = Depends(get_current_user)):
    workspace = _workspace(slug, db, current_user)
    rows = (db.query(ProjectSyncMapping)
            .filter(ProjectSyncMapping.workspace_id == workspace.id).all())
    return {"mappings": [_mapping_dict(m) for m in rows]}


@ws_router.post("/mappings")
async def upsert_mapping(slug: str, body: MappingBody, db: Session = Depends(get_db),
                         current_user: User = Depends(get_current_user)):
    """Create or replace the (repo, provider) mapping. v1 is 1:1 per (repo, provider)."""
    workspace = _workspace(slug, db, current_user)
    _require_owner(workspace, current_user)
    _validate_mapping_body(body)
    _repo_in_workspace(db, workspace, body.repository_id)

    row = (db.query(ProjectSyncMapping)
           .filter(ProjectSyncMapping.repository_id == body.repository_id,
                   ProjectSyncMapping.provider == body.provider).first())
    if not row:
        row = ProjectSyncMapping(workspace_id=workspace.id, repository_id=body.repository_id,
                                 provider=body.provider)
        db.add(row)
    row.external_project_id = body.external_project_id
    row.external_project_name = body.external_project_name
    row.status_map = body.status_map
    row.priority_map = body.priority_map
    row.label_map = body.label_map
    row.direction = body.direction
    row.auto_close_policy = body.auto_close_policy
    row.enabled = body.enabled
    db.commit()
    db.refresh(row)
    return _mapping_dict(row)


@ws_router.delete("/mappings/{mapping_id}")
async def delete_mapping(slug: str, mapping_id: str, db: Session = Depends(get_db),
                         current_user: User = Depends(get_current_user)):
    workspace = _workspace(slug, db, current_user)
    _require_owner(workspace, current_user)
    row = (db.query(ProjectSyncMapping)
           .filter(ProjectSyncMapping.id == mapping_id,
                   ProjectSyncMapping.workspace_id == workspace.id).first())
    if not row:
        raise HTTPException(status_code=404, detail="Mapping not found")
    db.delete(row)
    db.commit()
    return {"deleted": True}


@ws_router.post("/questions/{question_id}/push")
async def push_question(slug: str, question_id: str, provider: str = "linear",
                        db: Session = Depends(get_db),
                        current_user: User = Depends(get_current_user)):
    """Mirror one open spec question into the external tracker so it can be answered there
    (atlas #695). Member-allowed — it's a spec-authoring action, not a governance-config act;
    the answer flows back over the webhook and is recorded as the decision."""
    workspace = _workspace(slug, db, current_user)          # 403s non-members
    from ..services.sync import question_sync
    from ..models.document import Document, SpecQuestion
    q = db.query(SpecQuestion).filter(SpecQuestion.id == question_id).first()
    if not q:
        raise HTTPException(status_code=404, detail="Question not found")
    doc = db.query(Document).filter(Document.id == q.document_id).first()
    if not doc or getattr(doc, "workspace_id", None) != workspace.id:
        raise HTTPException(status_code=404, detail="Question not in this workspace")
    result = question_sync.push_question(db, question_id, provider)
    if result.get("status") == "skipped" and result.get("reason") == "no_mapping":
        raise HTTPException(status_code=400,
                            detail="No tracker mapping for this doc's repo/workspace — configure one first")
    return result


@ws_router.post("/push/{repo_id}/{number}")
async def manual_push(slug: str, repo_id: str, number: int, provider: str = "linear",
                      db: Session = Depends(get_db),
                      current_user: User = Depends(get_current_user)):
    """Manually push one atlas issue to its external counterpart (owner-gated)."""
    workspace = _workspace(slug, db, current_user)
    _require_owner(workspace, current_user)
    repo = _repo_in_workspace(db, workspace, repo_id)
    issue = (db.query(Issue)
             .filter(Issue.repository_id == repo.id, Issue.number == number).first())
    if not issue:
        raise HTTPException(status_code=404, detail="Issue not found")
    return engine.push_issue(db, issue.id, provider)


# ── repo-scoped: push an open question from the repo doc's spec-questions panel ────────────
@repo_router.post("/questions/{question_id}/push")
async def repo_push_question(owner: str, repo: str, question_id: str, provider: str = "linear",
                             db: Session = Depends(get_db),
                             current_user: User = Depends(get_current_user)):
    """Repo-bound twin of the workspace push (atlas #695) — the spec-questions panel is repo-scoped.
    Mirror one open spec question into the tracker so it can be answered there."""
    repository = (db.query(Repository).join(User, Repository.owner_id == User.id)
                  .filter(User.username == owner, Repository.name == repo).first())
    if not repository:
        raise HTTPException(status_code=404, detail="Repository not found")
    ensure_repo_access(repository, current_user, db)

    from ..models.document import Document, SpecQuestion
    from ..services.sync import question_sync
    q = db.query(SpecQuestion).filter(SpecQuestion.id == question_id).first()
    if not q:
        raise HTTPException(status_code=404, detail="Question not found")
    doc = db.query(Document).filter(Document.id == q.document_id).first()
    if not doc or getattr(doc, "repository_id", None) != repository.id:
        raise HTTPException(status_code=404, detail="Question not in this repository")
    result = question_sync.push_question(db, question_id, provider)
    if result.get("status") == "skipped" and result.get("reason") == "no_mapping":
        raise HTTPException(status_code=400,
                            detail="No tracker mapping for this repo — connect Linear + map this repo first")
    return result


# ── inbound webhook (PUBLIC) ──────────────────────────────────────────────────────────────
@webhook_router.post("/linear")
async def linear_webhook(request: Request, db: Session = Depends(get_db)):
    """Inbound Linear events. Trust = HMAC signature over the raw body; identity/routing come
    from the payload (org → workspace, team → mapping). Always 200 once the signature is
    valid, so Linear doesn't storm retries on a benign no-op; 401 only on a bad signature."""
    raw = await request.body()
    provider = registry.get_provider("linear")
    secret = settings.LINEAR_WEBHOOK_SECRET or ""
    if not provider.verify_webhook(dict(request.headers), raw, secret):
        raise HTTPException(status_code=401, detail="Invalid signature")

    try:
        payload = json.loads(raw.decode("utf-8"))
    except Exception:
        return {"status": "ignored", "reason": "unparseable"}

    routing = provider.route_webhook(payload)
    if not routing or not routing.external_id:
        return {"status": "ignored", "reason": "unroutable"}

    # Resolve workspace: by org id, else via an existing link on this external id.
    conn_row = None
    if routing.org_id:
        conn_row = (db.query(WorkspaceLinearConnection)
                    .filter(WorkspaceLinearConnection.linear_org_id == routing.org_id).first())
    link = (db.query(IssueSyncLink)
            .filter(IssueSyncLink.provider == "linear",
                    IssueSyncLink.entity_type == routing.entity_type,
                    IssueSyncLink.external_id == routing.external_id).first())
    workspace_id = (conn_row.workspace_id if conn_row else (link.workspace_id if link else None))
    if not workspace_id:
        return {"status": "ignored", "reason": "no_workspace"}

    # Resolve the field mapping: by (workspace, team) first, else via the linked issue's repo.
    mapping = None
    if routing.external_project_id:
        mapping = (db.query(ProjectSyncMapping)
                   .filter(ProjectSyncMapping.workspace_id == workspace_id,
                           ProjectSyncMapping.provider == "linear",
                           ProjectSyncMapping.external_project_id == routing.external_project_id).first())
    if not mapping and link:
        issue = db.query(Issue).filter(Issue.id == link.entity_id).first()
        if issue:
            mapping = engine.mapping_for(db, issue.repository_id, "linear")

    from ..services.sync.mapping import field_maps_from
    event = provider.parse_webhook(field_maps_from(mapping), payload)
    if not event:
        return {"status": "ignored", "reason": "unsupported_event"}
    try:
        # An open-question round-trip (atlas #695) takes precedence: if this event targets a
        # question-linked tracker issue, record the answer. Otherwise it's a plain issue sync.
        from ..services.sync import question_sync
        handled = question_sync.handle_webhook(db, "linear", event)
        if handled is not None:
            return handled
        return engine.apply_webhook_event(db, workspace_id, "linear", event, mapping=mapping)
    except Exception as exc:
        logger.warning("linear webhook apply failed: %s", exc)
        return {"status": "error", "reason": str(exc)}


# ── outbound trigger: enqueue a push on issue mutations ───────────────────────────────────
def _enqueue_push(event_type: str, data: dict) -> None:
    """On an issue change, enqueue an async push to the external tracker. Gated OFF by
    default; fast + best-effort so it never slows/breaks the emitting request. push_issue
    itself fast-skips issues whose repo has no mapping, so blanket enqueue is cheap."""
    if not settings.TRACKER_SYNC_ENABLED:
        return
    try:
        issue = data.get("issue") or {}
        issue_id = issue.get("id")
        if not issue_id:
            return
        from ..celery_app import celery
        celery.send_task("sync.push_issue",
                         kwargs={"issue_id": str(issue_id), "provider": "linear"},
                         countdown=10)
    except Exception as exc:
        logger.warning("sync push enqueue failed (%s): %s", event_type, exc)


for _evt in ("issue_created", "issue_state_changed", "issue_closed",
             "issue_labeled", "issue_assigned"):
    event_bus.on(_evt, _enqueue_push)
