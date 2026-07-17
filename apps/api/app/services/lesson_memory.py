"""Lesson semantic memory — embed + relevance-rank reflection lessons (atlas #259).

Mirrors ``issue_similarity``: embed a lesson's text via ``llm_router.embed`` (OpenAI 1536-d,
fail-open without a key) into pgvector, and retrieve the promoted lessons most RELEVANT to a task
by cosine similarity — so ``get_agent_context`` surfaces "the lessons that matter for THIS task",
not just the most recent. Fully fail-open: with no embed key, ``embed_lesson`` stores a NULL
vector and ``relevant_lessons`` returns [] so the caller falls back to a recency query.
"""

from __future__ import annotations

import hashlib
import logging
from typing import List, Optional

from sqlalchemy.orm import Session

from ..core.config import settings
from ..models.run_lesson import RunLesson
from . import llm_router

logger = logging.getLogger(__name__)


def _text(lesson: RunLesson) -> str:
    return f"{lesson.lesson or ''}\n{lesson.trigger or ''}".strip()


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def embed_lesson(db: Session, lesson: RunLesson) -> None:
    """Compute + store a lesson's embedding, skipping when unchanged + already embedded.
    Fail-open (NULL vector without a key). Flush, no commit."""
    text = _text(lesson)
    h = _hash(text)
    if lesson.content_hash == h and lesson.embedding is not None:
        return
    vec = llm_router.embed(text)  # None when disabled / no key / failure
    lesson.content_hash = h
    lesson.embedding = vec
    lesson.embedding_model = settings.DEDUP_EMBEDDING_MODEL if vec is not None else None
    db.flush()


def relevant_lessons(db: Session, repository_id, query: str, *, stack: Optional[str] = None,
                     limit: int = 8) -> List[RunLesson]:
    """Promoted lessons for this repo ranked by cosine relevance to ``query`` (a stack lesson
    only matches when its scope_value == stack). Empty when embeddings are unavailable — the
    caller then falls back to a recency query."""
    vec = llm_router.embed(query or "")
    if vec is None:
        return []
    dist = RunLesson.embedding.cosine_distance(vec).label("dist")
    rows = (
        db.query(RunLesson, dist)
        .filter(RunLesson.repository_id == repository_id,
                RunLesson.status == "promoted",
                RunLesson.embedding.isnot(None))
        .order_by(dist)
        .limit(max(limit * 3, limit))
        .all()
    )
    out: List[RunLesson] = []
    for lesson, _d in rows:
        if lesson.scope_kind == "stack" and lesson.scope_value and stack and lesson.scope_value != stack:
            continue
        out.append(lesson)
        if len(out) >= limit:
            break
    return out
