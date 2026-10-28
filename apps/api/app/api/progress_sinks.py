"""Settings › Progress tracking — a workspace's progress sinks (agent work journal, part F).
Mounted at /workspaces/{slug}/progress-sinks. Workspace owner/admin only; secrets are write-only."""

import json
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.crypto import encrypt_secret
from ..core.database import get_db
from ..middleware.auth import get_current_user
from ..models.progress_sink import SINK_EVENTS, SINK_KINDS, ProgressSink
from ..models.user import User
from ..models.workspace import Workspace
from ..rbac.enforcer import get_user_roles

router = APIRouter()


def _ws_manager(slug: str, db: Session, user: User) -> Workspace:
    ws = db.query(Workspace).filter(Workspace.slug == slug).first()
    if ws is None:
        raise HTTPException(status_code=404, detail="Workspace not found")
    if ws.owner_id != user.id and "admin" not in (get_user_roles(user.username, slug) or []):
        raise HTTPException(status_code=403, detail="Only the workspace owner or an admin can manage progress sinks")
    return ws


class AuthIn(BaseModel):
    type: str = Field(..., description="bearer | header | none")
    token: Optional[str] = None
    name: Optional[str] = None
    value: Optional[str] = None


class SinkIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    kind: str = "mcp"
    endpoint_url: str = Field(..., min_length=8)
    auth: Optional[AuthIn] = None
    events: List[str] = list(SINK_EVENTS)
    tool_name: Optional[str] = "record_progress"
    arg_map: Optional[dict] = None
    enabled: bool = True


class SinkPatch(BaseModel):
    name: Optional[str] = None
    endpoint_url: Optional[str] = None
    auth: Optional[AuthIn] = None
    events: Optional[List[str]] = None
    tool_name: Optional[str] = None
    arg_map: Optional[dict] = None
    enabled: Optional[bool] = None


def _validate(kind: Optional[str], url: Optional[str], events: Optional[list]) -> None:
    if kind is not None and kind not in SINK_KINDS:
        raise HTTPException(status_code=422, detail=f"kind must be one of {', '.join(SINK_KINDS)}")
    if url is not None and not url.startswith(("https://", "http://")):
        raise HTTPException(status_code=422, detail="endpoint_url must be an http(s) URL")
    if events is not None:
        bad = [e for e in events if e not in SINK_EVENTS]
        if bad:
            raise HTTPException(status_code=422, detail=f"Unknown events: {', '.join(bad)}")


def _auth_cipher(auth: Optional[AuthIn]) -> Optional[str]:
    if auth is None or auth.type == "none":
        return None
    if auth.type == "bearer" and auth.token:
        return encrypt_secret(json.dumps({"type": "bearer", "token": auth.token}))
    if auth.type == "header" and auth.name and auth.value:
        return encrypt_secret(json.dumps({"type": "header", "name": auth.name, "value": auth.value}))
    raise HTTPException(status_code=422, detail="auth needs a token (bearer) or a name and value (header)")


def _out(s: ProgressSink) -> dict:
    from ..services.progress_sinks import auth_of
    a = auth_of(s)
    return {"id": str(s.id), "name": s.name, "kind": s.kind, "enabled": s.enabled, "endpoint_url": s.endpoint_url,
            "auth": {"type": a.get("type", "none"), "header_name": a.get("name")} ,   # secrets never returned
            "events": s.events or [], "tool_name": s.tool_name, "arg_map": s.arg_map,
            "last_delivery_at": s.last_delivery_at.isoformat() if s.last_delivery_at else None,
            "last_error": s.last_error}


@router.get("")
async def list_sinks(slug: str, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    ws = _ws_manager(slug, db, current_user)
    rows = db.query(ProgressSink).filter(ProgressSink.workspace_id == ws.id).order_by(ProgressSink.created_at).all()
    return {"sinks": [_out(s) for s in rows], "available_events": list(SINK_EVENTS)}


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_sink(slug: str, data: SinkIn, db: Session = Depends(get_db),
                      current_user: User = Depends(get_current_user)):
    ws = _ws_manager(slug, db, current_user)
    _validate(data.kind, data.endpoint_url, data.events)
    s = ProgressSink(workspace_id=ws.id, name=data.name, kind=data.kind, endpoint_url=data.endpoint_url,
                     auth_encrypted=_auth_cipher(data.auth), events=data.events,
                     tool_name=(data.tool_name or "record_progress") if data.kind == "mcp" else None,
                     arg_map=data.arg_map, enabled=data.enabled, created_by_id=current_user.id)
    db.add(s)
    db.commit()
    db.refresh(s)
    return _out(s)


def _sink(ws: Workspace, sink_id: str, db: Session) -> ProgressSink:
    s = db.query(ProgressSink).filter(ProgressSink.id == sink_id, ProgressSink.workspace_id == ws.id).first()
    if s is None:
        raise HTTPException(status_code=404, detail="Progress sink not found")
    return s


@router.patch("/{sink_id}")
async def update_sink(slug: str, sink_id: str, data: SinkPatch, db: Session = Depends(get_db),
                      current_user: User = Depends(get_current_user)):
    ws = _ws_manager(slug, db, current_user)
    s = _sink(ws, sink_id, db)
    upd = data.model_dump(exclude_unset=True)
    _validate(None, upd.get("endpoint_url"), upd.get("events"))
    if "auth" in upd:
        s.auth_encrypted = _auth_cipher(data.auth)
    for k in ("name", "endpoint_url", "events", "tool_name", "arg_map", "enabled"):
        if k in upd:
            setattr(s, k, upd[k])
    db.commit()
    db.refresh(s)
    return _out(s)


@router.delete("/{sink_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_sink(slug: str, sink_id: str, db: Session = Depends(get_db),
                      current_user: User = Depends(get_current_user)):
    ws = _ws_manager(slug, db, current_user)
    db.delete(_sink(ws, sink_id, db))
    db.commit()


@router.post("/{sink_id}/test")
async def test_sink(slug: str, sink_id: str, db: Session = Depends(get_db),
                    current_user: User = Depends(get_current_user)):
    """Send a sample event now (synchronously) and report the result."""
    from ..services.progress_sinks import SinkError, deliver, sample_payload
    ws = _ws_manager(slug, db, current_user)
    s = _sink(ws, sink_id, db)
    try:
        deliver(db, s, sample_payload(ws.slug))
    except SinkError as e:
        return {"ok": False, "error": str(e)}
    return {"ok": True}
