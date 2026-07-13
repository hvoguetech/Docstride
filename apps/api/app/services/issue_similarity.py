"""Similar-issue detection (atlas #204, Phase 1) — embeddings-first, suggest-only, NO LLM.

Embed issue title+body (llm_router.embed → OpenAI 1536-d, fail-open without a key) into
pgvector, and find nearest neighbors by cosine for "possible duplicate / related issue"
suggestions — inline at create time (similar_to_text on a draft) and via a read endpoint
(similar_to_issue). Deliberately: no LLM adjudication and no auto-linking (later phases).
Fail-open throughout — no embed key → embeddings stay NULL → suggestions come back empty,
never an error.
"""

import hashlib
from typing import List, Optional

from sqlalchemy.orm import Session

from ..core.config import settings
from ..models.issue import Issue
from ..models.issue_embedding import IssueEmbedding
from . import llm_router


def _text(title: Optional[str], body: Optional[str]) -> str:
    return f"{title or ''}\n\n{body or ''}".strip()


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _serialize(issue: Issue, score: float) -> dict:
    return {
        "number": issue.number,
        "title": issue.title,
        "status": issue.state.value if hasattr(issue.state, "value") else str(issue.state),
        "score": round(float(score), 4),
    }


def embed_issue(db: Session, issue: Issue) -> Optional[IssueEmbedding]:
    """Compute + upsert an issue's embedding, skipping when the content is unchanged and
    already embedded. Fail-open: with no embed key the row is stored with a NULL vector
    (so it's tracked and re-tried once a key exists). Flush, no commit."""
    text = _text(issue.title, getattr(issue, "body", None))
    h = _hash(text)
    row = db.query(IssueEmbedding).filter(IssueEmbedding.issue_id == issue.id).first()
    if row is not None and row.content_hash == h and row.embedding is not None:
        return row  # unchanged + already embedded

    vec = llm_router.embed(text)  # None when disabled / no key / failure
    if row is None:
        row = IssueEmbedding(issue_id=issue.id, repository_id=issue.repository_id, content_hash=h)
        db.add(row)
    row.content_hash = h
    row.embedding = vec
    row.embedding_model = settings.DEDUP_EMBEDDING_MODEL if vec is not None else None
    db.flush()
    return row


def find_similar(db: Session, repository_id, vec: Optional[List[float]], *,
                 exclude_issue_id=None, top_k: int = 5, min_score: float = 0.75) -> List[dict]:
    """Repo-scoped cosine nearest-neighbors for a query vector, filtered to >= min_score
    (cosine similarity = 1 - cosine_distance). Empty when vec is None (fail-open)."""
    if vec is None:
        return []
    dist = IssueEmbedding.embedding.cosine_distance(vec).label("dist")
    q = (
        db.query(Issue, dist)
        .join(IssueEmbedding, IssueEmbedding.issue_id == Issue.id)
        .filter(IssueEmbedding.repository_id == repository_id,
                IssueEmbedding.embedding.isnot(None))
    )
    if exclude_issue_id is not None:
        q = q.filter(Issue.id != exclude_issue_id)
    rows = q.order_by(dist).limit(max(top_k * 3, top_k)).all()

    out = []
    for issue, d in rows:
        score = 1.0 - float(d)
        if score >= min_score:
            out.append(_serialize(issue, score))
    return out[:top_k]


def similar_to_issue(db: Session, issue: Issue, *, top_k: int = 5, min_score: float = 0.75) -> List[dict]:
    """Similar issues to an existing issue (embeds it first if needed)."""
    row = embed_issue(db, issue)
    vec = row.embedding if row is not None else None
    return find_similar(db, issue.repository_id, vec,
                        exclude_issue_id=issue.id, top_k=top_k, min_score=min_score)


def similar_to_text(db: Session, repository_id, title: Optional[str], body: Optional[str], *,
                    top_k: int = 5, min_score: float = 0.75) -> List[dict]:
    """Similar issues to a DRAFT (title+body) before the issue exists — the inline
    create-time dedup path. Embeds the query only; stores nothing."""
    vec = llm_router.embed(_text(title, body))
    return find_similar(db, repository_id, vec, top_k=top_k, min_score=min_score)


def backfill(db: Session, repository_id) -> dict:
    """Embed every issue in a repo that isn't up to date. Returns counts. Safe to re-run
    (embed_issue skips unchanged). Intended for a one-off / periodic populate."""
    issues = db.query(Issue).filter(Issue.repository_id == repository_id).all()
    embedded = 0
    for iss in issues:
        row = embed_issue(db, iss)
        if row is not None and row.embedding is not None:
            embedded += 1
    return {"issues": len(issues), "embedded": embedded}
