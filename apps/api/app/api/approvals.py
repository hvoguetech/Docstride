"""Custom document-approval workflows API (atlas #679).

Workspace owners DEFINE workflows (ordered stages, each gated by a custom Command + a responsible
user); members RUN a workflow over a document and resolve blocked runs. All under
``/workspaces/{slug}/approvals``. The gate evaluation + advance/ask logic lives in
``services.approval_engine``."""

from __future__ import annotations

import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..core.access import workspace_roles
from ..core.database import get_db
from ..middleware.auth import get_current_user
from ..models.user import User
from ..models.workspace import Workspace
from ..models.repository import Repository
from ..models.document import Document
from ..models.command import Command
from ..models.approval_workflow import (
    ApprovalWorkflow, ApprovalStage, ApprovalRun, ApprovalStageResult,
)
from ..services import approval_engine

approvals_router = APIRouter()   # mounted at /workspaces/{slug}/approvals


# ── helpers ──────────────────────────────────────────────────────────────────

def _ws_or_404(slug: str, db: Session) -> Workspace:
    ws = db.query(Workspace).filter(Workspace.slug == slug).first()
    if not ws:
        raise HTTPException(status_code=404, detail="Workspace not found")
    return ws


def _require_owner(ws: Workspace, user: User) -> None:
    if ws.owner_id != user.id:
        raise HTTPException(status_code=403, detail="Only the workspace owner can manage approval workflows")


def _require_member(ws: Workspace, user: User, db: Session) -> None:
    if ws.owner_id == user.id or bool(workspace_roles(db, user, ws)):
        return
    raise HTTPException(status_code=403, detail="You must be a member of this workspace")


def _workflow_or_404(db: Session, ws: Workspace, wf_id: str) -> ApprovalWorkflow:
    try:
        wf = db.query(ApprovalWorkflow).filter(
            ApprovalWorkflow.id == uuid.UUID(wf_id), ApprovalWorkflow.workspace_id == ws.id).first()
    except (ValueError, TypeError):
        wf = None
    if wf is None:
        raise HTTPException(status_code=404, detail="Workflow not found")
    return wf


def _run_or_404(db: Session, ws: Workspace, run_id: str) -> ApprovalRun:
    try:
        run = db.query(ApprovalRun).filter(
            ApprovalRun.id == uuid.UUID(run_id), ApprovalRun.workspace_id == ws.id).first()
    except (ValueError, TypeError):
        run = None
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    return run


def _doc_in_ws_or_404(db: Session, ws: Workspace, document_id: str) -> Document:
    try:
        doc = db.query(Document).filter(Document.id == uuid.UUID(document_id)).first()
    except (ValueError, TypeError):
        doc = None
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    doc_ws = doc.workspace_id
    if doc_ws is None and doc.repository_id is not None:
        repo = db.query(Repository).filter(Repository.id == doc.repository_id).first()
        doc_ws = repo.workspace_id if repo else None
    if str(doc_ws) != str(ws.id):
        raise HTTPException(status_code=404, detail="Document not in this workspace")
    return doc


# ── schemas ──────────────────────────────────────────────────────────────────

class StageInput(BaseModel):
    name: str
    gate_command_slug: Optional[str] = None      # a Command in this workspace (the gate)
    responsible_username: Optional[str] = None   # who gets asked on fail


class WorkflowInput(BaseModel):
    name: str
    description: Optional[str] = None
    enabled: bool = True
    stages: list[StageInput] = []


class StageOut(BaseModel):
    id: str
    position: int
    name: str
    gate_command_slug: Optional[str]
    responsible_username: Optional[str]


class WorkflowOut(BaseModel):
    id: str
    name: str
    description: Optional[str]
    enabled: bool
    stages: list[StageOut]


class StageResultOut(BaseModel):
    position: int
    verdict: Optional[str]
    response: Optional[str]
    question_id: Optional[str]
    created_at: Optional[str]


class RunOut(BaseModel):
    id: str
    workflow_id: str
    workflow_name: Optional[str]
    document_id: str
    current_position: int
    status: str
    results: list[StageResultOut]


def _stage_out(s: ApprovalStage, cmd_slugs: dict, unames: dict) -> StageOut:
    return StageOut(id=str(s.id), position=s.position, name=s.name,
                    gate_command_slug=cmd_slugs.get(s.gate_command_id),
                    responsible_username=unames.get(s.responsible_user_id))


def _workflow_out(db: Session, wf: ApprovalWorkflow) -> WorkflowOut:
    stages = sorted(wf.stages, key=lambda s: s.position)
    cmd_ids = [s.gate_command_id for s in stages if s.gate_command_id]
    user_ids = [s.responsible_user_id for s in stages if s.responsible_user_id]
    cmd_slugs = {c.id: c.slug for c in db.query(Command).filter(Command.id.in_(cmd_ids)).all()} if cmd_ids else {}
    unames = {u.id: u.username for u in db.query(User).filter(User.id.in_(user_ids)).all()} if user_ids else {}
    return WorkflowOut(id=str(wf.id), name=wf.name, description=wf.description, enabled=wf.enabled,
                       stages=[_stage_out(s, cmd_slugs, unames) for s in stages])


def _run_out(db: Session, run: ApprovalRun) -> RunOut:
    return RunOut(
        id=str(run.id), workflow_id=str(run.workflow_id),
        workflow_name=run.workflow.name if run.workflow else None,
        document_id=str(run.document_id), current_position=run.current_position, status=run.status,
        results=[StageResultOut(position=r.position, verdict=r.verdict, response=r.response,
                                question_id=str(r.question_id) if r.question_id else None,
                                created_at=r.created_at.isoformat() if r.created_at else None)
                 for r in sorted(run.results, key=lambda x: x.created_at or x.position)])


def _build_stages(db: Session, ws: Workspace, wf: ApprovalWorkflow, stages: list[StageInput]) -> None:
    """(Re)build a workflow's stages from input, resolving command slug + responsible username."""
    for i, si in enumerate(stages):
        cmd = None
        if si.gate_command_slug:
            cmd = db.query(Command).filter(
                Command.workspace_id == ws.id, Command.slug == si.gate_command_slug.strip().lower()).first()
            if cmd is None:
                raise HTTPException(status_code=422, detail=f"gate command '{si.gate_command_slug}' not found")
        user = None
        if si.responsible_username:
            user = db.query(User).filter(User.username == si.responsible_username.strip()).first()
            if user is None:
                raise HTTPException(status_code=422, detail=f"user '{si.responsible_username}' not found")
        db.add(ApprovalStage(workflow_id=wf.id, position=i, name=si.name.strip() or f"Stage {i + 1}",
                             gate_command_id=(cmd.id if cmd else None),
                             responsible_user_id=(user.id if user else None)))


# ── workflow definition (owner) ───────────────────────────────────────────────

@approvals_router.post("/workflows", response_model=WorkflowOut, status_code=201)
async def create_workflow(slug: str, body: WorkflowInput, db: Session = Depends(get_db),
                          current_user: User = Depends(get_current_user)):
    ws = _ws_or_404(slug, db)
    _require_owner(ws, current_user)
    if not (body.name or "").strip():
        raise HTTPException(status_code=422, detail="name is required")
    wf = ApprovalWorkflow(workspace_id=ws.id, name=body.name.strip(), description=body.description,
                          enabled=body.enabled, created_by_id=current_user.id)
    db.add(wf); db.flush()
    _build_stages(db, ws, wf, body.stages)
    db.commit(); db.refresh(wf)
    return _workflow_out(db, wf)


@approvals_router.get("/workflows", response_model=list[WorkflowOut])
async def list_workflows(slug: str, db: Session = Depends(get_db),
                         current_user: User = Depends(get_current_user)):
    ws = _ws_or_404(slug, db)
    _require_member(ws, current_user, db)
    rows = db.query(ApprovalWorkflow).filter(
        ApprovalWorkflow.workspace_id == ws.id).order_by(ApprovalWorkflow.created_at).all()
    return [_workflow_out(db, wf) for wf in rows]


@approvals_router.get("/workflows/{wf_id}", response_model=WorkflowOut)
async def get_workflow(slug: str, wf_id: str, db: Session = Depends(get_db),
                       current_user: User = Depends(get_current_user)):
    ws = _ws_or_404(slug, db)
    _require_member(ws, current_user, db)
    return _workflow_out(db, _workflow_or_404(db, ws, wf_id))


@approvals_router.put("/workflows/{wf_id}", response_model=WorkflowOut)
async def replace_workflow(slug: str, wf_id: str, body: WorkflowInput, db: Session = Depends(get_db),
                           current_user: User = Depends(get_current_user)):
    ws = _ws_or_404(slug, db)
    _require_owner(ws, current_user)
    wf = _workflow_or_404(db, ws, wf_id)
    wf.name = (body.name or wf.name).strip()
    wf.description = body.description
    wf.enabled = body.enabled
    for s in list(wf.stages):
        db.delete(s)
    db.flush()
    _build_stages(db, ws, wf, body.stages)
    db.commit(); db.refresh(wf)
    return _workflow_out(db, wf)


@approvals_router.delete("/workflows/{wf_id}", status_code=204)
async def delete_workflow(slug: str, wf_id: str, db: Session = Depends(get_db),
                          current_user: User = Depends(get_current_user)):
    ws = _ws_or_404(slug, db)
    _require_owner(ws, current_user)
    db.delete(_workflow_or_404(db, ws, wf_id)); db.commit()


# ── runs (member) ─────────────────────────────────────────────────────────────

class StartRunInput(BaseModel):
    document_id: str


@approvals_router.post("/workflows/{wf_id}/runs", response_model=RunOut, status_code=201)
async def start_run(slug: str, wf_id: str, body: StartRunInput, db: Session = Depends(get_db),
                    current_user: User = Depends(get_current_user)):
    """Run a workflow over a document — evaluates gates and advances/asks until it blocks or finishes."""
    ws = _ws_or_404(slug, db)
    _require_member(ws, current_user, db)
    wf = _workflow_or_404(db, ws, wf_id)
    if not wf.enabled:
        raise HTTPException(status_code=409, detail="Workflow is disabled")
    if not wf.stages:
        raise HTTPException(status_code=422, detail="Workflow has no stages")
    doc = _doc_in_ws_or_404(db, ws, body.document_id)
    run = approval_engine.start_run(db, wf, doc, current_user.id)
    return _run_out(db, run)


@approvals_router.get("/runs", response_model=list[RunOut])
async def list_runs(slug: str, document_id: Optional[str] = None, db: Session = Depends(get_db),
                    current_user: User = Depends(get_current_user)):
    ws = _ws_or_404(slug, db)
    _require_member(ws, current_user, db)
    q = db.query(ApprovalRun).filter(ApprovalRun.workspace_id == ws.id)
    if document_id:
        try:
            q = q.filter(ApprovalRun.document_id == uuid.UUID(document_id))
        except (ValueError, TypeError):
            raise HTTPException(status_code=422, detail="invalid document_id")
    rows = q.order_by(ApprovalRun.created_at.desc()).limit(100).all()
    return [_run_out(db, r) for r in rows]


@approvals_router.get("/runs/{run_id}", response_model=RunOut)
async def get_run(slug: str, run_id: str, db: Session = Depends(get_db),
                  current_user: User = Depends(get_current_user)):
    ws = _ws_or_404(slug, db)
    _require_member(ws, current_user, db)
    return _run_out(db, _run_or_404(db, ws, run_id))


@approvals_router.post("/runs/{run_id}/retry", response_model=RunOut)
async def retry_run(slug: str, run_id: str, db: Session = Depends(get_db),
                    current_user: User = Depends(get_current_user)):
    """Re-evaluate a blocked run's current stage (after the responsible person resolved the question)."""
    ws = _ws_or_404(slug, db)
    _require_member(ws, current_user, db)
    run = _run_or_404(db, ws, run_id)
    if run.status in ("approved", "cancelled", "rejected"):
        raise HTTPException(status_code=409, detail=f"Run is {run.status}")
    run = approval_engine.retry(db, run, current_user.id)
    return _run_out(db, run)
