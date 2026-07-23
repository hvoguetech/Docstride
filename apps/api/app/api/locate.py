"""Locate — cross-artifact search (atlas #394, epic #393).

One natural-language query, fanned across the three lanes and stitched via the real link graph:
  • DEFINED     — spec matches (DocumentChunk content), grouped by document.
  • TRACKED     — issues matching the text, each stitched to the specs it's linked to
                  (issue_document_table) + its PRs (LinkedPullRequest) + commits (LinkedCommit).
  • IMPLEMENTED — code matches (code_index hybrid search: FTS + pgvector).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..core.access import ensure_repo_access
from ..core.database import get_db
from ..middleware.auth import get_current_user_or_api_key
from ..models.user import User
from ..models.repository import Repository
from ..models.document import Document, DocumentChunk
from ..models.issue import Issue
from ..models.linked_pr import LinkedPullRequest
from ..models.linked_commit import LinkedCommit
from ..models.reference import issue_document_table
from ..services import code_index

router = APIRouter()


def _repo_or_404(owner: str, repo: str, db: Session, user: User) -> Repository:
    repository = (
        db.query(Repository).join(User, Repository.owner_id == User.id)
        .filter(User.username == owner, Repository.name == repo).first()
    )
    if not repository:
        raise HTTPException(status_code=404, detail="Repository not found")
    ensure_repo_access(repository, user, db)
    return repository


def _snippet(text: str, q: str, width: int = 160) -> str:
    t = (text or "").replace("\n", " ")
    i = t.lower().find(q.lower())
    if i < 0:
        return t[:width].strip()
    start = max(0, i - 40)
    return ("…" if start else "") + t[start:start + width].strip() + "…"


@router.get("/locate")
async def locate(
    owner: str, repo: str,
    q: str = Query(..., min_length=2, description="What to locate (functionality, feature, term)"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Find where a functionality is defined (spec), tracked (issue → PR/commit), and implemented (code)."""
    repository = _repo_or_404(owner, repo, db, current_user)
    like = f"%{q.strip()}%"

    # DEFINED — spec chunk matches, deduped to distinct documents (with the nearest heading + snippet).
    specs: list[dict] = []
    seen_docs: set = set()
    for doc_id, heading, content, title in (
        db.query(DocumentChunk.document_id, DocumentChunk.heading, DocumentChunk.content, Document.title)
        .join(Document, Document.id == DocumentChunk.document_id)
        .filter(Document.repository_id == repository.id, DocumentChunk.content.ilike(like))
        .order_by(DocumentChunk.chunk_index)
        .limit(40).all()
    ):
        if doc_id in seen_docs:
            continue
        seen_docs.add(doc_id)
        specs.append({"id": str(doc_id), "title": title or "Untitled", "heading": heading, "snippet": _snippet(content, q)})
        if len(specs) >= 6:
            break

    # TRACKED — matching issues stitched to their specs + PRs + commits.
    issues: list[dict] = []
    for iss in (
        db.query(Issue)
        .filter(Issue.repository_id == repository.id, or_(Issue.title.ilike(like), Issue.body.ilike(like)))
        .order_by(Issue.updated_at.desc())
        .limit(8).all()
    ):
        doc_ids = [r[0] for r in db.query(issue_document_table.c.document_id)
                   .filter(issue_document_table.c.issue_id == iss.id).all()]
        linked_specs = (
            [{"id": str(i), "title": t or "Untitled"} for i, t in
             db.query(Document.id, Document.title).filter(Document.id.in_(doc_ids)).all()]
            if doc_ids else []
        )
        prs = [{"number": p.github_pr_number, "url": p.github_pr_url, "state": p.state}
               for p in db.query(LinkedPullRequest).filter(LinkedPullRequest.issue_id == iss.id).all()]
        commits = [{"sha": (c.commit_sha or "")[:10], "url": c.commit_url}
                   for c in db.query(LinkedCommit).filter(LinkedCommit.issue_id == iss.id).all()]
        issues.append({
            "number": iss.number, "title": iss.title,
            "state": iss.state.value if hasattr(iss.state, "value") else str(iss.state),
            "specs": linked_specs, "prs": prs, "commits": commits,
        })

    # IMPLEMENTED — hybrid code search (FTS + pgvector when embeddings exist).
    code = code_index.search(db, query=q, repository_id=repository.id, limit=8)

    return {"query": q, "specs": specs, "issues": issues, "code": code}
