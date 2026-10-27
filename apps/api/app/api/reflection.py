"""Reflection memory API — review the lessons the reflection engine drafts (atlas #259).

Repo-scoped. Reads are open to anyone with repo access (agents included — they can see the
promoted lessons that shape their context). Promote/dismiss are the accountability gate:
**human-only**, since promoting elevates an agent-drafted lesson into memory that steers future
runs (advisory, surfaced in get_agent_context). Only ``promoted`` lessons feed future runs.
"""

from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..models.run_lesson import RunLesson, LESSON_STATUSES
from ..models.skill import Skill
from ..models.user import User
from ..services import reflect_engine  # noqa: F401 — registers ReflectionEngine on the port (API side)
from ..core.actors import acts_as_agent
from .documents import get_repository_or_404

router = APIRouter()


def _slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").strip().lower()).strip("-")
    return (s[:70] or "lesson")


class LessonResponse(BaseModel):
    id: str
    lesson: str
    trigger: str | None = None
    scope_kind: str
    scope_value: str | None = None
    status: str
    source_run_id: str | None = None
    issue_id: str | None = None
    created_at: str | None = None


def _to_response(l: RunLesson) -> LessonResponse:
    return LessonResponse(
        id=str(l.id), lesson=l.lesson, trigger=l.trigger, scope_kind=l.scope_kind,
        scope_value=l.scope_value, status=l.status,
        source_run_id=str(l.source_run_id) if l.source_run_id else None,
        issue_id=str(l.issue_id) if l.issue_id else None,
        created_at=str(l.created_at) if l.created_at else None,
    )


def _require_human(u: User) -> None:
    if acts_as_agent(u):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Accountability action: only a human can review lessons")


def _embed(db: Session, lesson: RunLesson) -> None:
    """Best-effort embed a lesson for relevance recall — never blocks the review action."""
    try:
        from ..services import lesson_memory
        lesson_memory.embed_lesson(db, lesson)
    except Exception:  # pragma: no cover - embedding is best-effort / fail-open
        pass


def _lesson_or_404(db: Session, repository, lesson_id: str) -> RunLesson:
    try:
        lesson = (db.query(RunLesson)
                  .filter(RunLesson.id == lesson_id, RunLesson.repository_id == repository.id).first())
    except Exception:
        lesson = None  # malformed UUID
    if lesson is None:
        raise HTTPException(status_code=404, detail="Lesson not found")
    return lesson


@router.get("", response_model=list[LessonResponse])
async def list_lessons(owner: str, repo: str, status: str | None = None,
                       db: Session = Depends(get_db),
                       current_user: User = Depends(get_current_user_or_api_key)):
    """This repo's lessons, newest first. ``status`` filters (proposed|promoted|dismissed)."""
    repository = get_repository_or_404(owner, repo, db, current_user)
    q = db.query(RunLesson).filter(RunLesson.repository_id == repository.id)
    if status:
        if status not in LESSON_STATUSES:
            raise HTTPException(status_code=422, detail=f"invalid status; one of {list(LESSON_STATUSES)}")
        q = q.filter(RunLesson.status == status)
    rows = q.order_by(RunLesson.created_at.desc()).limit(200).all()
    return [_to_response(l) for l in rows]


@router.post("/{lesson_id}/promote", response_model=LessonResponse)
async def promote_lesson(owner: str, repo: str, lesson_id: str,
                         db: Session = Depends(get_db),
                         current_user: User = Depends(get_current_user)):
    """Promote a proposed lesson so it starts steering future runs (human-only)."""
    _require_human(current_user)
    repository = get_repository_or_404(owner, repo, db, current_user)
    lesson = _lesson_or_404(db, repository, lesson_id)
    lesson.status = "promoted"
    lesson.reviewed_by_id = current_user.id
    _embed(db, lesson)   # promoted lessons are embedded for relevance recall (fail-open)
    db.commit()
    db.refresh(lesson)
    return _to_response(lesson)


@router.post("/{lesson_id}/dismiss", response_model=LessonResponse)
async def dismiss_lesson(owner: str, repo: str, lesson_id: str,
                         db: Session = Depends(get_db),
                         current_user: User = Depends(get_current_user)):
    """Dismiss a lesson so it never surfaces (human-only)."""
    _require_human(current_user)
    repository = get_repository_or_404(owner, repo, db, current_user)
    lesson = _lesson_or_404(db, repository, lesson_id)
    lesson.status = "dismissed"
    lesson.reviewed_by_id = current_user.id
    db.commit()
    db.refresh(lesson)
    return _to_response(lesson)


class ToSkillRequest(BaseModel):
    name: str | None = None      # display name; defaults from the lesson
    slug: str | None = None


class ToSkillResponse(BaseModel):
    skill_slug: str
    lesson_id: str


@router.post("/{lesson_id}/promote-to-skill", response_model=ToSkillResponse,
             status_code=status.HTTP_201_CREATED)
async def promote_lesson_to_skill(owner: str, repo: str, lesson_id: str,
                                  body: ToSkillRequest | None = None,
                                  db: Session = Depends(get_db),
                                  current_user: User = Depends(get_current_user)):
    """Turn a lesson into a durable workspace **skill** (procedural memory) — human-only.

    The reflection loop closes here: a proposed takeaway becomes a reusable SKILL.md-style unit
    that gets injected into future runs' ``~/.claude/skills``. Also marks the lesson promoted.
    Requires the project to live in a workspace (skills are workspace-scoped).
    """
    _require_human(current_user)
    repository = get_repository_or_404(owner, repo, db, current_user)
    if not repository.workspace_id:
        raise HTTPException(status_code=400,
                            detail="Skills are workspace-scoped; put this project in a workspace first")
    lesson = _lesson_or_404(db, repository, lesson_id)

    name = (body.name if body else None) or (lesson.lesson[:60].strip() if lesson.lesson else "Lesson")
    slug = _slugify((body.slug if body else None) or name)
    if db.query(Skill).filter(Skill.workspace_id == repository.workspace_id, Skill.slug == slug).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail=f"A skill with slug '{slug}' already exists in this workspace")

    description = lesson.trigger or f"Lesson learned in {owner}/{repo}"
    db.add(Skill(
        workspace_id=repository.workspace_id, slug=slug, name=name,
        description=description, body=lesson.lesson, is_active=True, created_by_id=current_user.id,
    ))
    # Elevate the lesson too (promotion implies approval).
    lesson.status = "promoted"
    lesson.reviewed_by_id = current_user.id
    _embed(db, lesson)
    db.commit()
    return ToSkillResponse(skill_slug=slug, lesson_id=str(lesson.id))
