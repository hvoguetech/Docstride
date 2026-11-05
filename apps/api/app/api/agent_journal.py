"""Agent work journal routes on an issue (docs/agent-work-journal-plan.md): plan, progress,
feedback, questions and bulk subtasks. Mounted at /repos/{owner}/{repo}/issues.

API-key callable (agents); human-only actions (answering a question) are gated in the service."""

from typing import Any, List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.actors import via_api_key
from ..core.database import get_db
from ..middleware.auth import get_current_user_or_api_key
from ..models.user import User
from ..services import agent_journal as journal
from ..core.issue_lock import lock_issue

router = APIRouter()


def _issue(owner: str, repo: str, number: int, db: Session, user: User):
    from .issues import _get_issue_or_404
    return _get_issue_or_404(owner, repo, number, db, user)


async def _status_event(issue, old: Optional[str], new: Optional[str], user, repository) -> None:
    if old and new and old != new:
        from .agent import _emit_status_changed
        await _emit_status_changed(issue, old, new, user, repository)
        journal_status = {"old_status": old, "new_status": new}
        from ..services import progress_sinks
        from ..core.database import SessionLocal
        db = SessionLocal()
        try:   # status changes are forwarded too (own short session: the request's is committed)
            progress_sinks.queue(db, "status_changed", issue, user, journal_status)
            db.commit()
        finally:
            db.close()


# ── A. plan ────────────────────────────────────────────────────────────────────


class PlanStepIn(BaseModel):
    # `text` and status `todo` are accepted for the older working-memory plan API (atlas #259).
    title: Optional[str] = Field(None, max_length=300)
    text: Optional[str] = Field(None, max_length=300)
    detail: Optional[str] = None
    status: Optional[str] = None

    def normalized(self) -> dict:
        title = (self.title or self.text or "").strip()
        status = "pending" if self.status == "todo" else self.status
        return {"title": title, "detail": self.detail, "status": status}


class PlanIn(BaseModel):
    steps: List[PlanStepIn]
    expected_version: Optional[int] = None


class StepPatch(BaseModel):
    status: Optional[str] = None
    title: Optional[str] = None
    detail: Optional[str] = None


@router.get("/{number}/plan")
async def get_plan(owner: str, repo: str, number: int, db: Session = Depends(get_db),
                   current_user: User = Depends(get_current_user_or_api_key)):
    _repo, issue = _issue(owner, repo, number, db, current_user)
    return journal.plan_view(db, issue)


@router.put("/{number}/plan")
async def put_plan(owner: str, repo: str, number: int, data: PlanIn, db: Session = Depends(get_db),
                   current_user: User = Depends(get_current_user_or_api_key)):
    _repo, issue = _issue(owner, repo, number, db, current_user)
    issue = await lock_issue(db, issue)   # one change at a time on this issue
    return journal.set_plan(db, issue, [s.normalized() for s in data.steps], current_user, data.expected_version)


@router.patch("/{number}/plan/steps/{step}")
async def patch_step(owner: str, repo: str, number: int, step: str, data: StepPatch,
                     db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key)):
    _repo, issue = _issue(owner, repo, number, db, current_user)
    issue = await lock_issue(db, issue)   # one change at a time on this issue
    return journal.update_step(db, issue, step, data.model_dump(exclude_unset=True), current_user)


# ── B. progress ────────────────────────────────────────────────────────────────


class ProgressIn(BaseModel):
    summary: str = Field(..., min_length=1, max_length=8000)
    step: Optional[str] = None
    percent: Optional[int] = None
    run_id: Optional[str] = None
    client_key: Optional[str] = Field(None, max_length=120)


@router.post("/{number}/progress", status_code=201)
async def post_progress(owner: str, repo: str, number: int, data: ProgressIn, db: Session = Depends(get_db),
                        current_user: User = Depends(get_current_user_or_api_key)):
    _repo, issue = _issue(owner, repo, number, db, current_user)
    c = journal.post_progress(db, issue, current_user, summary=data.summary, step=data.step,
                              percent=data.percent, run_id=data.run_id, client_key=data.client_key)
    return {"id": str(c.id), "kind": c.kind, "summary": c.body, "meta": c.meta or {},
            "created_at": c.created_at.isoformat() if c.created_at else None,
            "agent_activity": journal.agent_activity(db, issue)}


# ── C. feedback + questions ─────────────────────────────────────────────────────


class AddressedIn(BaseModel):
    note: Optional[str] = None


class QuestionIn(BaseModel):
    # One question, or many at once (`questions`, e.g. one per line from the issue page).
    question: Optional[str] = Field(None, max_length=4000)
    questions: List[str] = []
    # person | agent — default: an agent caller asks a person, a person asks the agent.
    to: Optional[str] = None
    options: List[str] = []
    allow_other: bool = True
    notify: Optional[str] = None


class ResolveIn(BaseModel):
    answer_id: Optional[str] = None


class FollowUpIn(BaseModel):
    text: str = Field(..., min_length=1, max_length=8000)


class AnswerIn(BaseModel):
    choice: Optional[str] = None
    text: Optional[str] = None


@router.get("/{number}/feedback")
async def get_feedback(owner: str, repo: str, number: int, peek: bool = Query(False),
                       db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key)):
    _repo, issue = _issue(owner, repo, number, db, current_user)
    return journal.get_feedback(db, issue, current_user, peek=peek)


@router.post("/{number}/feedback/{comment_id}/addressed")
async def mark_addressed(owner: str, repo: str, number: int, comment_id: str, data: AddressedIn = AddressedIn(),
                         db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key)):
    _repo, issue = _issue(owner, repo, number, db, current_user)
    issue = await lock_issue(db, issue)   # one change at a time on this issue
    return journal.mark_addressed(db, issue, comment_id, current_user, data.note)


@router.get("/{number}/questions")
async def list_questions(owner: str, repo: str, number: int, status: Optional[str] = Query(None),
                         direction: Optional[str] = Query(None), db: Session = Depends(get_db),
                         current_user: User = Depends(get_current_user_or_api_key)):
    _repo, issue = _issue(owner, repo, number, db, current_user)
    return journal.list_questions(db, issue, status_filter=status, direction=direction)


@router.post("/{number}/questions", status_code=201)
async def ask_question(owner: str, repo: str, number: int, data: QuestionIn, db: Session = Depends(get_db),
                       current_user: User = Depends(get_current_user_or_api_key)):
    repository, issue = _issue(owner, repo, number, db, current_user)
    texts = list(data.questions) + ([data.question] if data.question else [])
    out = journal.ask_questions(db, repository, issue, current_user, questions=texts, to=data.to,
                                options=data.options, allow_other=data.allow_other, notify=data.notify)
    await _status_event(issue, out.pop("old_status"), out["status"], current_user, repository)
    return out


@router.post("/{number}/questions/{question_id}/resolve")
async def resolve_question(owner: str, repo: str, number: int, question_id: str, data: ResolveIn = ResolveIn(),
                           db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key)):
    _repo, issue = _issue(owner, repo, number, db, current_user)
    issue = await lock_issue(db, issue)   # one change at a time on this issue
    return journal.resolve_question(db, issue, current_user, question_id=question_id, answer_id=data.answer_id)


@router.post("/{number}/questions/{question_id}/follow-up", status_code=201)
async def follow_up(owner: str, repo: str, number: int, question_id: str, data: FollowUpIn,
                    db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key)):
    _repo, issue = _issue(owner, repo, number, db, current_user)
    issue = await lock_issue(db, issue)   # one change at a time on this issue
    return journal.follow_up_question(db, issue, current_user, question_id=question_id, text=data.text)


@router.post("/{number}/questions/{question_id}/answer", status_code=201)
async def answer_question(owner: str, repo: str, number: int, question_id: str, data: AnswerIn,
                          db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key)):
    repository, issue = _issue(owner, repo, number, db, current_user)
    issue = await lock_issue(db, issue)   # one change at a time on this issue
    out = journal.answer_question(db, issue, current_user, question_id=question_id, choice=data.choice, text=data.text)
    await _status_event(issue, out.pop("old_status"), out["status"], current_user, repository)
    return out


# ── team: several agents on one parent (agent-readiness M5) ──────────────────────


@router.get("/{number}/team")
async def get_team(owner: str, repo: str, number: int, db: Session = Depends(get_db),
                   current_user: User = Depends(get_current_user_or_api_key)):
    """One lane per subtask — who's on it, plan step, latest progress, run state, questions, PRs, stuck —
    plus a rollup. For the lead agent and the parent issue's Team card."""
    _repo, issue = _issue(owner, repo, number, db, current_user)
    from ..services import agent_team
    return agent_team.team_view(db, issue)


# ── D. subtasks ─────────────────────────────────────────────────────────────────


class SubtaskIn(BaseModel):
    title: str = Field(..., min_length=1, max_length=255)
    body: Optional[str] = None
    type: Optional[str] = None
    priority: Optional[str] = None
    key: Optional[str] = Field(None, max_length=80)
    # Route the subtask to someone (username). An agent assignee reserves it: other agents don't see
    # it in their ready queue and can't claim it (agent-readiness M5).
    assignee: Optional[str] = Field(None, max_length=80)
    # Agent loop (docs/agent-loop-plan.md): a lead agent may set the subtask's track (a track key) and its
    # phases. Without a track the subtask takes its parent's when ``inherit`` is on.
    track: Optional[str] = Field(None, max_length=40)
    phases: Optional[List[dict]] = None


class SubtasksIn(BaseModel):
    items: List[SubtaskIn]
    inherit: bool = True


@router.post("/{number}/subtasks", status_code=201)
async def create_subtasks(owner: str, repo: str, number: int, data: SubtasksIn, db: Session = Depends(get_db),
                          current_user: User = Depends(get_current_user_or_api_key)) -> Any:
    repository, parent = _issue(owner, repo, number, db, current_user)
    out = journal.create_subtasks(db, repository, parent, current_user, [i.model_dump() for i in data.items],
                                  inherit=data.inherit, via_key=via_api_key(current_user))
    if out["created"]:
        await _announce_subtasks(db, repository, parent, out["created"], current_user)
    return out


async def _announce_subtasks(db: Session, repository, parent, created: list, user) -> None:
    """Automations see each child's issue_created (flagged quiet, so no per-child Slack); the batch
    sends ONE subtasks_created notification."""
    from ..models.issue import Issue
    from ..services.event_bus import event_bus
    actor = {"id": str(user.id), "username": user.username, "user_type": getattr(user, "user_type", "human")}
    repo_ref = {"id": str(repository.id), "name": repository.name}
    try:
        for c in created:
            child = db.query(Issue).filter(Issue.id == c["id"]).first()
            if child is None:
                continue
            await event_bus.emit("issue_created", {
                "issue": {"id": str(child.id), "title": child.title, "number": child.number, "state": "open",
                          "priority": str(child.priority.value) if child.priority is not None else "normal"},
                "actor": actor, "repository": repo_ref, "quiet": True, "parent_number": parent.number})
        from ..services.notifications import notify_assignment
        await notify_assignment("subtasks_created", {
            "parent": {"number": parent.number, "title": parent.title}, "count": len(created),
            "actor": actor, "repository": repo_ref})
    except Exception:  # pragma: no cover - notifications are best-effort
        pass
