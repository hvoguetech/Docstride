"""Custom spec-pipeline graphs API (atlas #436) — CRUD over workspace-scoped spec pipeline graphs.

Mirrors the agent-pipelines API: reads open to workspace access; create/update/delete are human +
workspace-owner only. A workspace can clone a built-in (``from_builtin``) and mark ONE active
(``is_active``) to override its workflow's built-in spec pipeline. The editor is the React Flow
builder reused from agent pipelines, with stage nodes from the ``GET /spec-pipelines`` catalog.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..models.spec_pipeline_graph import SpecPipelineGraph
from ..models.user import User
from ..schemas.spec_pipeline_graph import (
    SpecPipelineGraphCreate, SpecPipelineGraphResponse, SpecPipelineGraphUpdate)
from ..services.spec_pipeline import definitions
from .agents import _require_human, _require_owner, _ws_or_404

spec_pipeline_graphs_ws_router = APIRouter()


def _get_or_404(slug: str, pipeline_id: str, db: Session) -> SpecPipelineGraph:
    ws = _ws_or_404(slug, db)
    row = (
        db.query(SpecPipelineGraph)
        .filter(SpecPipelineGraph.workspace_id == ws.id, SpecPipelineGraph.id == pipeline_id)
        .first()
    )
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Spec pipeline not found")
    return row


def _deactivate_others(db: Session, ws_id, keep_id) -> None:
    """Enforce at most one active spec pipeline per workspace."""
    (
        db.query(SpecPipelineGraph)
        .filter(SpecPipelineGraph.workspace_id == ws_id, SpecPipelineGraph.id != keep_id,
                SpecPipelineGraph.is_active.is_(True))
        .update({SpecPipelineGraph.is_active: False}, synchronize_session=False)
    )


@spec_pipeline_graphs_ws_router.get("", response_model=list[SpecPipelineGraphResponse])
async def list_graphs(slug: str, db: Session = Depends(get_db),
                      current_user: User = Depends(get_current_user_or_api_key)):
    ws = _ws_or_404(slug, db)
    rows = (
        db.query(SpecPipelineGraph)
        .filter(SpecPipelineGraph.workspace_id == ws.id)
        .order_by(SpecPipelineGraph.updated_at.desc())
        .all()
    )
    return [SpecPipelineGraphResponse.model_validate(r) for r in rows]


@spec_pipeline_graphs_ws_router.get("/{pipeline_id}", response_model=SpecPipelineGraphResponse)
async def get_graph(slug: str, pipeline_id: str, db: Session = Depends(get_db),
                    current_user: User = Depends(get_current_user_or_api_key)):
    return SpecPipelineGraphResponse.model_validate(_get_or_404(slug, pipeline_id, db))


@spec_pipeline_graphs_ws_router.post("", response_model=SpecPipelineGraphResponse,
                                     status_code=status.HTTP_201_CREATED)
async def create_graph(slug: str, body: SpecPipelineGraphCreate, db: Session = Depends(get_db),
                       current_user: User = Depends(get_current_user)):
    _require_human(current_user)
    ws = _ws_or_404(slug, db)
    _require_owner(ws, current_user)
    if not (body.name or "").strip():
        raise HTTPException(status_code=422, detail="A pipeline name is required")
    graph = body.graph or {}
    # Clone a built-in's stages into an editable graph when asked (and no graph was supplied).
    if body.from_builtin and not graph.get("nodes"):
        graph = definitions.graph_from_builtin(body.from_builtin)
    row = SpecPipelineGraph(
        workspace_id=ws.id, name=body.name.strip(), description=body.description or "",
        graph=graph, created_by_id=current_user.id,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return SpecPipelineGraphResponse.model_validate(row)


@spec_pipeline_graphs_ws_router.patch("/{pipeline_id}", response_model=SpecPipelineGraphResponse)
async def update_graph(slug: str, pipeline_id: str, body: SpecPipelineGraphUpdate,
                       db: Session = Depends(get_db),
                       current_user: User = Depends(get_current_user)):
    _require_human(current_user)
    ws = _ws_or_404(slug, db)
    _require_owner(ws, current_user)
    row = _get_or_404(slug, pipeline_id, db)
    data = body.model_dump(exclude_unset=True)
    if "name" in data and not (data["name"] or "").strip():
        raise HTTPException(status_code=422, detail="A pipeline name is required")
    if data.get("is_active"):
        _deactivate_others(db, ws.id, row.id)
    for field, value in data.items():
        setattr(row, field, value)
    db.commit()
    db.refresh(row)
    return SpecPipelineGraphResponse.model_validate(row)


@spec_pipeline_graphs_ws_router.delete("/{pipeline_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_graph(slug: str, pipeline_id: str, db: Session = Depends(get_db),
                       current_user: User = Depends(get_current_user)):
    _require_human(current_user)
    ws = _ws_or_404(slug, db)
    _require_owner(ws, current_user)
    row = _get_or_404(slug, pipeline_id, db)
    db.delete(row)
    db.commit()
    return
