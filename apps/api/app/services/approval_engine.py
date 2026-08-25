"""Orchestrator for custom document-approval workflows (atlas #679).

Walks an ``ApprovalRun`` through its workflow's ordered stages. For the current stage it calls the
stage's gate (a custom ``Command`` — webhook to an external LLM service, or an in-app prompt) via
``command_dispatch.run_command`` and reads a ``{verdict, response, question}`` gate contract:

  * PASS → record the result, advance to the next stage. When the LAST stage passes, drive the
    document's real approval (``signoff_status='approved'`` + lock), attributed to the human who
    STARTED the run (accountability stays human-anchored).
  * FAIL / gate error → record the result, post the gate's question to the stage's responsible user
    (a ``SpecQuestion`` classified ``needs_decision`` + a ``Mention`` to their inbox), and BLOCK.

A blocked run is resumed with ``retry`` once the responsible person has resolved the question — it
re-evaluates the same stage from scratch. ``settle`` loops passing stages so one call drives the run
as far as it can (until it blocks, finishes, or errors)."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from . import capability_contract, command_dispatch
from ..models.approval_workflow import ApprovalRun, ApprovalStage, ApprovalStageResult
from ..models.command import Command
from ..models.document import Document, DocumentRevision, SpecQuestion, next_question_ref
from ..models.mention import Mention

logger = logging.getLogger(__name__)

_MAX_CONTENT = 24000   # cap the document text sent to a gate


def _doc_text(db: Session, doc: Document) -> str:
    """The document's current body text — content_text lives on the current DocumentRevision."""
    if not doc.current_revision_id:
        return ""
    rev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    return (rev.content_text if rev and rev.content_text else "") or ""


# ── payload + gate-response parsing ───────────────────────────────────────────

def _doc_payload(db: Session, doc: Document, stage: ApprovalStage, run: ApprovalRun) -> dict:
    """The gate's input: the document under review + the stage + prior verdicts (so a gate can see
    what earlier stages decided). ``input`` mirrors the prompt-command convention (the user message)."""
    prior = [{"stage": r.position, "verdict": r.verdict, "response": r.response}
             for r in run.results if r.verdict]
    content = (_doc_text(db, doc) or "")[:_MAX_CONTENT]
    return {
        "document": {"id": str(doc.id), "title": doc.title, "content": content,
                     "readiness": getattr(doc, "readiness", None)},
        "stage": {"name": stage.name, "position": stage.position},
        "prior_results": prior,
        # spec_writer prompt-commands read payload["input"] as the user message.
        "input": f"Approval gate '{stage.name}' for document '{doc.title}':\n\n{content}",
    }


def _parse_gate(out: dict) -> dict:
    """Normalize ``run_command`` output to the gate contract {verdict, response, question?} + carry
    the invocation id. Safe-by-default: anything unparseable or contract-invalid is treated as a FAIL
    (never silently advance an approval on an ambiguous gate response)."""
    inv = out.get("invocation_id") if isinstance(out, dict) else None
    data = out
    # A prompt gate returns {"result": <text>}; the LLM text is expected to be the gate JSON.
    if isinstance(out, dict) and "verdict" not in out and isinstance(out.get("result"), str):
        raw = out["result"].strip()
        try:
            parsed = json.loads(_strip_fence(raw))
            data = parsed if isinstance(parsed, dict) else {}
        except Exception:
            return {"verdict": "fail", "response": raw[:2000], "invocation_id": inv,
                    "question": "The approval gate did not return a clear pass/fail — please review."}
    try:
        v = capability_contract.validate("gate", data if isinstance(data, dict) else {})
    except capability_contract.ContractError as e:
        return {"verdict": "fail", "response": str(e), "invocation_id": inv,
                "question": "The approval gate returned an invalid response — please review."}
    v["invocation_id"] = inv
    return v


def _strip_fence(text: str) -> str:
    """Drop a leading ```json / ``` fence if the model wrapped its JSON."""
    t = text.strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[1] if "\n" in t else t[3:]
        if t.rstrip().endswith("```"):
            t = t.rstrip()[:-3]
    return t.strip()


# ── side effects: ask the responsible person, apply final approval ────────────

def _ask_responsible(db: Session, run: ApprovalRun, stage: ApprovalStage, doc: Document,
                     question: str) -> Optional[str]:
    """On a gate FAIL: record the question on the document (a needs_decision SpecQuestion) and route
    it to the stage's responsible user (a Mention → their inbox + notifications). Returns the
    SpecQuestion id."""
    sq = SpecQuestion(
        document_id=doc.id, ref=next_question_ref(db, doc.id),
        question=f"[Approval · {stage.name}] {question}",
        classification="needs_decision", source="manual", status="open",
    )
    db.add(sq); db.flush()
    responsible_id = stage.responsible_user_id
    if responsible_id is not None:
        exists = db.query(Mention).filter(
            Mention.source_type == "approval_gate", Mention.source_id == doc.id,
            Mention.mentioned_user_id == responsible_id, Mention.is_read.is_(False)).first()
        if exists is None:
            db.add(Mention(
                source_type="approval_gate", source_id=doc.id,
                repository_id=doc.repository_id, workspace_id=run.workspace_id,
                mentioned_user_id=responsible_id, author_id=run.started_by_id,
            ))
    return str(sq.id)


def _apply_final_approval(db: Session, doc: Document, run: ApprovalRun) -> None:
    """The final stage passed → the workflow is the approval of record: mark the document approved +
    lock it, anchored to the human who started the run (approval accountability stays human)."""
    now = datetime.now(timezone.utc)
    doc.signoff_status = "approved"
    doc.signed_off_at = now
    if not doc.is_locked:
        doc.is_locked = True
        doc.locked_by_id = run.started_by_id
        doc.locked_at = now
        if hasattr(doc, "lock_reason"):
            doc.lock_reason = f"Approved via workflow run {run.id}"


# ── stage evaluation + run driving ────────────────────────────────────────────

def _stages(run: ApprovalRun) -> list[ApprovalStage]:
    return sorted(run.workflow.stages, key=lambda s: s.position)


def _evaluate_stage(db: Session, run: ApprovalRun, actor_id) -> str:
    """Evaluate the run's CURRENT stage once. Mutates the run (advance / block / approve) and records
    an ApprovalStageResult. Returns the new run status."""
    stages = _stages(run)
    if run.current_position >= len(stages):
        run.status = "approved"
        return run.status
    stage = stages[run.current_position]
    doc = db.query(Document).filter(Document.id == run.document_id).first()
    if doc is None:
        run.status = "cancelled"
        return run.status

    cmd = db.query(Command).filter(Command.id == stage.gate_command_id).first() if stage.gate_command_id else None
    if cmd is None or not cmd.enabled:
        verdict = {"verdict": "error", "response": "stage has no runnable gate command",
                   "question": "This approval stage has no gate configured — please fix the workflow.",
                   "invocation_id": None}
    else:
        try:
            out = command_dispatch.run_command(db, cmd, _doc_payload(db, doc, stage, run), actor_id=actor_id)
            verdict = _parse_gate(out)
        except command_dispatch.DispatchError as e:
            verdict = {"verdict": "error", "response": f"gate call failed: {e}",
                       "question": f"The approval gate could not be reached: {e}", "invocation_id": None}

    passed = verdict.get("verdict") == "pass"
    question_id = None
    if not passed:
        question_id = _ask_responsible(db, run, stage, doc, verdict.get("question")
                                       or "This approval gate did not pass — please review.")
        run.status = "blocked"
    else:
        run.current_position += 1
        if run.current_position >= len(stages):
            _apply_final_approval(db, doc, run)
            run.status = "approved"
        else:
            run.status = "running"

    inv = verdict.get("invocation_id")
    db.add(ApprovalStageResult(
        run_id=run.id, stage_id=stage.id, position=stage.position,
        verdict=verdict.get("verdict"), response=(verdict.get("response") or "")[:8000],
        question_id=question_id, invocation_id=(uuid_or_none(inv)),
    ))
    return run.status


def uuid_or_none(val):
    import uuid as _uuid
    try:
        return _uuid.UUID(str(val)) if val else None
    except (ValueError, TypeError):
        return None


def settle(db: Session, run: ApprovalRun, actor_id, *, max_iters: int = 25) -> ApprovalRun:
    """Drive the run through as many passing stages as it can in one call — until it blocks, finishes,
    or errors. Each iteration is one gate call (kept bounded; approval workflows have few stages)."""
    iters = 0
    while run.status == "running" and iters < max_iters:
        _evaluate_stage(db, run, actor_id)
        iters += 1
    db.commit(); db.refresh(run)
    return run


def start_run(db: Session, workflow, document: Document, started_by_id) -> ApprovalRun:
    """Create a run over ``document`` for ``workflow`` and settle it."""
    run = ApprovalRun(workflow_id=workflow.id, document_id=document.id,
                      workspace_id=workflow.workspace_id, current_position=0,
                      status="running", started_by_id=started_by_id)
    db.add(run); db.commit(); db.refresh(run)
    return settle(db, run, started_by_id)


def retry(db: Session, run: ApprovalRun, actor_id) -> ApprovalRun:
    """Re-evaluate a blocked run's current stage (e.g. after the responsible person resolved the
    question) and settle onward."""
    if run.status in ("approved", "rejected", "cancelled"):
        return run
    run.status = "running"
    return settle(db, run, actor_id)
