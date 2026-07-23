"""Agent-pipelines API (atlas #377) — CRUD over workspace-scoped agent pipeline graphs.

Reads open to workspace access; create/update/delete are human + workspace-owner only (same
accountability rules as the agents catalog). v1 stores/serves the React Flow graph; per-node
execution is a follow-on.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..models.user import User
from ..models.agent_pipeline import AgentPipeline
from ..schemas.agent_pipeline import PipelineResponse, PipelineCreate, PipelineUpdate
from ..services import pipeline_validation
from .agents import _require_human, _ws_or_404, _require_owner

agent_pipelines_ws_router = APIRouter()


def _get_or_404(slug: str, pipeline_id: str, db: Session) -> AgentPipeline:
    ws = _ws_or_404(slug, db)
    row = (
        db.query(AgentPipeline)
        .filter(AgentPipeline.workspace_id == ws.id, AgentPipeline.id == pipeline_id)
        .first()
    )
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pipeline not found")
    return row


@agent_pipelines_ws_router.get("", response_model=list[PipelineResponse])
async def list_pipelines(slug: str, db: Session = Depends(get_db),
                         current_user: User = Depends(get_current_user_or_api_key)):
    ws = _ws_or_404(slug, db)
    rows = (
        db.query(AgentPipeline)
        .filter(AgentPipeline.workspace_id == ws.id)
        .order_by(AgentPipeline.updated_at.desc())
        .all()
    )
    return [PipelineResponse.model_validate(r) for r in rows]


class ValidateBody(BaseModel):
    graph: dict = Field(default_factory=dict)


@agent_pipelines_ws_router.post("/validate")
async def validate_graph(slug: str, body: ValidateBody, db: Session = Depends(get_db),
                         current_user: User = Depends(get_current_user_or_api_key)):
    """Authoritative validation of a pipeline graph (saved or unsaved) against the workspace's
    agents. Returns ``{issues: [{level, code, message, node_id?}]}``. A run must not dispatch a
    pipeline that has any ``error`` issue."""
    ws = _ws_or_404(slug, db)
    return {"issues": pipeline_validation.validate_pipeline(db, ws, body.graph or {})}


@agent_pipelines_ws_router.get("/{pipeline_id}", response_model=PipelineResponse)
async def get_pipeline(slug: str, pipeline_id: str, db: Session = Depends(get_db),
                       current_user: User = Depends(get_current_user_or_api_key)):
    return PipelineResponse.model_validate(_get_or_404(slug, pipeline_id, db))


@agent_pipelines_ws_router.post("", response_model=PipelineResponse, status_code=status.HTTP_201_CREATED)
async def create_pipeline(slug: str, body: PipelineCreate, db: Session = Depends(get_db),
                          current_user: User = Depends(get_current_user)):
    _require_human(current_user)
    ws = _ws_or_404(slug, db)
    _require_owner(ws, current_user)
    if not (body.name or "").strip():
        raise HTTPException(status_code=422, detail="A pipeline name is required")
    row = AgentPipeline(
        workspace_id=ws.id, name=body.name.strip(), description=body.description or "",
        graph=body.graph or {}, created_by_id=current_user.id,
    )
    db.add(row); db.commit(); db.refresh(row)
    return PipelineResponse.model_validate(row)


@agent_pipelines_ws_router.patch("/{pipeline_id}", response_model=PipelineResponse)
async def update_pipeline(slug: str, pipeline_id: str, body: PipelineUpdate, db: Session = Depends(get_db),
                          current_user: User = Depends(get_current_user)):
    _require_human(current_user)
    ws = _ws_or_404(slug, db)
    _require_owner(ws, current_user)
    row = _get_or_404(slug, pipeline_id, db)
    data = body.model_dump(exclude_unset=True)
    if "name" in data and not (data["name"] or "").strip():
        raise HTTPException(status_code=422, detail="A pipeline name is required")
    for field, value in data.items():
        setattr(row, field, value)
    db.commit(); db.refresh(row)
    return PipelineResponse.model_validate(row)


@agent_pipelines_ws_router.delete("/{pipeline_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_pipeline(slug: str, pipeline_id: str, db: Session = Depends(get_db),
                          current_user: User = Depends(get_current_user)):
    _require_human(current_user)
    ws = _ws_or_404(slug, db)
    _require_owner(ws, current_user)
    row = _get_or_404(slug, pipeline_id, db)
    db.delete(row); db.commit()
    return
