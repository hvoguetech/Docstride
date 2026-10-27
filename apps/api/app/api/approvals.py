"""Custom document-approval workflows API (atlas #679).

Workspace owners DEFINE workflows (ordered stages, each gated by a custom Command + a responsible
user); members RUN a workflow over a document and resolve blocked runs. All under
``/workspaces/{slug}/approvals``. The gate evaluation + advance/ask logic lives in
``services.approval_engine``."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..core.access import workspace_roles
from ..core.database import get_db
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..models.user import User
from ..models.workspace import Workspace
from ..models.repository import Repository
from ..models.document import Document, SpecQuestion
from ..models.command import Command
from ..models.approval_workflow import (
    ApprovalWorkflow, ApprovalStage, ApprovalRun, ApprovalStageResult, WORKFLOW_DRIVERS,
)
from ..services import approval_engine, agent_authz
from ..core.actors import acts_as_agent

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


def _require_agent_or_member(ws: Workspace, user: User, db: Session) -> None:
    """The agent-driven surface: a human member/owner OR the workspace's bound approvals agent (its
    scoped gpc_ key). A bound agent is additionally confined by AGENT_TOOL_ENFORCEMENT to its
    workspace + allow-listed approval tools, so this only widens WHO, not WHAT."""
    if agent_authz.is_bound_agent(user):
        if str(getattr(user, "agent_workspace_id", None)) == str(ws.id):
            return
        raise HTTPException(status_code=403, detail="Agent key is scoped to a different workspace")
    _require_member(ws, user, db)


def _require_human(user: User) -> None:
    if acts_as_agent(user):
        raise HTTPException(status_code=403, detail="Only a human can do the final approval")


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
    criteria: Optional[str] = None               # the standard the agent reasons against (#680)
    gate_command_slug: Optional[str] = None      # (legacy gate-driven) a Command in this workspace
    responsible_username: Optional[str] = None   # who gets asked on fail


class WorkflowInput(BaseModel):
    name: str
    description: Optional[str] = None
    enabled: bool = True
    driver: str = "agent"                        # 'agent' (external agent via MCP) | 'gates' (legacy)
    stages: list[StageInput] = []


class StageOut(BaseModel):
    id: str
    position: int
    name: str
    criteria: Optional[str]
    gate_command_slug: Optional[str]
    responsible_username: Optional[str]


class WorkflowOut(BaseModel):
    id: str
    name: str
    description: Optional[str]
    enabled: bool
    driver: str
    stages: list[StageOut]


class StageResultOut(BaseModel):
    position: int
    action: Optional[str]
    verdict: Optional[str]
    response: Optional[str]
    actor: Optional[str]          # who did this step (username, or external label e.g. a Slack name)
    stage_name: Optional[str]     # the stage this event belongs to (None for start/approve)
    question_id: Optional[str]
    created_at: Optional[str]


class QuestionOut(BaseModel):
    id: str
    ref: Optional[str]
    question: str
    answer: Optional[str]
    status: str
    answered_by_external: Optional[dict]


class RunOut(BaseModel):
    id: str
    workflow_id: str
    workflow_name: Optional[str]
    workflow_driver: str
    document_id: str
    document_title: Optional[str]
    current_position: int
    current_stage: Optional[StageOut]
    status: str
    results: list[StageResultOut]
    open_questions: list[QuestionOut]


def _stage_out(s: ApprovalStage, cmd_slugs: dict, unames: dict) -> StageOut:
    return StageOut(id=str(s.id), position=s.position, name=s.name, criteria=s.criteria,
                    gate_command_slug=cmd_slugs.get(s.gate_command_id),
                    responsible_username=unames.get(s.responsible_user_id))


def _workflow_out(db: Session, wf: ApprovalWorkflow) -> WorkflowOut:
    stages = sorted(wf.stages, key=lambda s: s.position)
    cmd_ids = [s.gate_command_id for s in stages if s.gate_command_id]
    user_ids = [s.responsible_user_id for s in stages if s.responsible_user_id]
    cmd_slugs = {c.id: c.slug for c in db.query(Command).filter(Command.id.in_(cmd_ids)).all()} if cmd_ids else {}
    unames = {u.id: u.username for u in db.query(User).filter(User.id.in_(user_ids)).all()} if user_ids else {}
    return WorkflowOut(id=str(wf.id), name=wf.name, description=wf.description, enabled=wf.enabled,
                       driver=getattr(wf, "driver", "agent"),
                       stages=[_stage_out(s, cmd_slugs, unames) for s in stages])


def _run_out(db: Session, run: ApprovalRun) -> RunOut:
    wf = run.workflow
    stages = sorted(wf.stages, key=lambda s: s.position) if wf else []
    cmd_ids = [s.gate_command_id for s in stages if s.gate_command_id]
    user_ids = [s.responsible_user_id for s in stages if s.responsible_user_id]
    cmd_slugs = {c.id: c.slug for c in db.query(Command).filter(Command.id.in_(cmd_ids)).all()} if cmd_ids else {}
    unames = {u.id: u.username for u in db.query(User).filter(User.id.in_(user_ids)).all()} if user_ids else {}
    cur = stages[run.current_position] if 0 <= run.current_position < len(stages) else None
    doc = db.query(Document).filter(Document.id == run.document_id).first()
    open_qs = (db.query(SpecQuestion)
               .filter(SpecQuestion.document_id == run.document_id,
                       SpecQuestion.classification == "needs_decision")
               .order_by(SpecQuestion.created_at.desc()).limit(20).all())
    # Resolve per-result actor (a user by id, else the external label) + the stage name for the timeline.
    actor_ids = [r.created_by_id for r in run.results if r.created_by_id]
    actor_names = ({u.id: u.username for u in db.query(User).filter(User.id.in_(actor_ids)).all()}
                   if actor_ids else {})
    stage_names = {s.id: s.name for s in stages}

    def _actor(r):
        # actor_label is set only on 'answer' events = the real (external, e.g. Slack) answerer, which
        # is the meaningful actor there — prefer it over the relaying caller.
        return r.actor_label or actor_names.get(r.created_by_id)

    return RunOut(
        id=str(run.id), workflow_id=str(run.workflow_id),
        workflow_name=wf.name if wf else None,
        workflow_driver=getattr(wf, "driver", "agent") if wf else "agent",
        document_id=str(run.document_id), document_title=doc.title if doc else None,
        current_position=run.current_position,
        current_stage=_stage_out(cur, cmd_slugs, unames) if cur else None,
        status=run.status,
        results=[StageResultOut(position=r.position, action=r.action, verdict=r.verdict,
                                response=r.response, actor=_actor(r),
                                stage_name=stage_names.get(r.stage_id),
                                question_id=str(r.question_id) if r.question_id else None,
                                created_at=r.created_at.isoformat() if r.created_at else None)
                 for r in sorted(run.results, key=lambda x: (x.created_at or datetime.min))],
        open_questions=[QuestionOut(id=str(q.id), ref=q.ref, question=q.question, answer=q.answer,
                                    status=q.status, answered_by_external=q.answered_by_external)
                        for q in open_qs])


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
                             criteria=(si.criteria or None),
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
    driver = (body.driver or "agent").strip().lower()
    if driver not in WORKFLOW_DRIVERS:
        raise HTTPException(status_code=422, detail=f"driver must be one of {list(WORKFLOW_DRIVERS)}")
    wf = ApprovalWorkflow(workspace_id=ws.id, name=body.name.strip(), description=body.description,
                          enabled=body.enabled, driver=driver, created_by_id=current_user.id)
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
    driver = (body.driver or wf.driver or "agent").strip().lower()
    if driver not in WORKFLOW_DRIVERS:
        raise HTTPException(status_code=422, detail=f"driver must be one of {list(WORKFLOW_DRIVERS)}")
    wf.driver = driver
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
async def list_runs(slug: str, document_id: Optional[str] = None, status: Optional[str] = None,
                    db: Session = Depends(get_db),
                    current_user: User = Depends(get_current_user_or_api_key)):
    """List runs. The approvals agent polls this with ``status=awaiting_agent`` to find work."""
    ws = _ws_or_404(slug, db)
    _require_agent_or_member(ws, current_user, db)
    q = db.query(ApprovalRun).filter(ApprovalRun.workspace_id == ws.id)
    if document_id:
        try:
            q = q.filter(ApprovalRun.document_id == uuid.UUID(document_id))
        except (ValueError, TypeError):
            raise HTTPException(status_code=422, detail="invalid document_id")
    if status:
        q = q.filter(ApprovalRun.status == status)
    rows = q.order_by(ApprovalRun.created_at.desc()).limit(100).all()
    return [_run_out(db, r) for r in rows]


@approvals_router.get("/runs/{run_id}", response_model=RunOut)
async def get_run(slug: str, run_id: str, db: Session = Depends(get_db),
                  current_user: User = Depends(get_current_user_or_api_key)):
    """Full run context: document + current stage (incl. its criteria) + history + open questions.
    The agent calls this to decide."""
    ws = _ws_or_404(slug, db)
    _require_agent_or_member(ws, current_user, db)
    return _run_out(db, _run_or_404(db, ws, run_id))


@approvals_router.post("/runs/{run_id}/retry", response_model=RunOut)
async def retry_run(slug: str, run_id: str, db: Session = Depends(get_db),
                    current_user: User = Depends(get_current_user)):
    """(Gate-driven only) re-evaluate a blocked run's current stage after the question is resolved."""
    ws = _ws_or_404(slug, db)
    _require_member(ws, current_user, db)
    run = _run_or_404(db, ws, run_id)
    if run.status in ("approved", "cancelled", "rejected", "needs_rework"):
        raise HTTPException(status_code=409, detail=f"Run is {run.status}")
    run = approval_engine.retry(db, run, current_user.id)
    return _run_out(db, run)


# ── agent-driven transitions (scoped-key OR member) ───────────────────────────

class AdvanceInput(BaseModel):
    rationale: str
    from_position: Optional[int] = None      # optimistic concurrency — the stage the agent acts on


class AskInput(BaseModel):
    question: str
    from_position: Optional[int] = None


class AnswerInput(BaseModel):
    question_id: str
    answer: str
    answered_by_label: Optional[str] = None                 # e.g. "Jane – Legal"
    answered_by_external: Optional[dict] = None             # {"source":"slack","id":"U123","label":"…"}


class RejectInput(BaseModel):
    reason: str


def _agent_run(slug: str, run_id: str, db: Session, user: User) -> tuple[Workspace, ApprovalRun]:
    ws = _ws_or_404(slug, db)
    _require_agent_or_member(ws, user, db)
    return ws, _run_or_404(db, ws, run_id)


def _guard(fn):
    """Map ApprovalStateError → 409 so an invalid transition is a clean conflict, not a 500."""
    try:
        return fn()
    except approval_engine.ApprovalStateError as e:
        raise HTTPException(status_code=409, detail=str(e))


@approvals_router.post("/runs/{run_id}/advance", response_model=RunOut)
async def advance_run(slug: str, run_id: str, body: AdvanceInput, db: Session = Depends(get_db),
                      current_user: User = Depends(get_current_user_or_api_key)):
    """The agent judged the current stage met → advance (rationale required). Final stage → parks at
    awaiting_final_approval; it does NOT approve (a human must)."""
    ws, run = _agent_run(slug, run_id, db, current_user)
    run = _guard(lambda: approval_engine.agent_advance(
        db, run, current_user.id, body.rationale, from_position=body.from_position))
    return _run_out(db, run)


@approvals_router.post("/runs/{run_id}/ask", response_model=RunOut)
async def ask_run(slug: str, run_id: str, body: AskInput, db: Session = Depends(get_db),
                  current_user: User = Depends(get_current_user_or_api_key)):
    """The agent needs a human decision → post a question on the doc + block. The agent delivers it to
    Slack; Atlas records it and (backstop) notifies the responsible person's Atlas inbox."""
    ws, run = _agent_run(slug, run_id, db, current_user)
    run, _qid = _guard(lambda: approval_engine.agent_ask(
        db, run, current_user.id, body.question, from_position=body.from_position))
    return _run_out(db, run)


@approvals_router.post("/runs/{run_id}/answer", response_model=RunOut)
async def answer_run(slug: str, run_id: str, body: AnswerInput, db: Session = Depends(get_db),
                     current_user: User = Depends(get_current_user_or_api_key)):
    """The agent relays a human's answer (e.g. a Slack reply) + who said it → run returns to
    awaiting_agent so the agent re-decides."""
    ws, run = _agent_run(slug, run_id, db, current_user)
    run = _guard(lambda: approval_engine.agent_answer(
        db, run, body.question_id, body.answer, answered_by_label=body.answered_by_label,
        answered_by_external=body.answered_by_external, actor_id=current_user.id))
    return _run_out(db, run)


@approvals_router.post("/runs/{run_id}/reject", response_model=RunOut)
async def reject_run(slug: str, run_id: str, body: RejectInput, db: Session = Depends(get_db),
                     current_user: User = Depends(get_current_user_or_api_key)):
    """The doc can't be approved as-is → send it back to the author (Document.readiness=needs_rework)."""
    ws, run = _agent_run(slug, run_id, db, current_user)
    run = _guard(lambda: approval_engine.agent_reject(db, run, current_user.id, body.reason))
    return _run_out(db, run)


@approvals_router.post("/runs/{run_id}/approve", response_model=RunOut)
async def approve_run(slug: str, run_id: str, db: Session = Depends(get_db),
                      current_user: User = Depends(get_current_user)):
    """The HUMAN-only final approval — signs off + locks the document. Only valid once the agent has
    cleared every stage (awaiting_final_approval). The line the agent can never cross."""
    ws = _ws_or_404(slug, db)
    _require_member(ws, current_user, db)
    _require_human(current_user)
    run = _run_or_404(db, ws, run_id)
    run = _guard(lambda: approval_engine.human_approve(db, run, current_user.id))
    return _run_out(db, run)
