"""Semantic code index API (atlas #130).

  POST /repos/{owner}/{repo}/code-index/reindex  — (owner) build/refresh the repo's index
  GET  /repos/{owner}/{repo}/code-index/search   — hybrid search (repo-scoped)

Retrieval is what the Planner (#131) calls via the MCP search_code tool.
"""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from ..core.access import ensure_repo_access
from ..core.database import get_db
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..models.repository import Repository
from ..models.user import User
from ..services import code_index

router = APIRouter()


def _repo_or_404(owner: str, repo: str, db: Session, current_user: User) -> Repository:
    repository = (db.query(Repository)
                  .join(User, Repository.owner_id == User.id)
                  .filter(User.username == owner, Repository.name == repo)
                  .first())
    if not repository:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")
    ensure_repo_access(repository, current_user, db)
    return repository


@router.post("/reindex")
async def reindex(owner: str, repo: str, background: BackgroundTasks,
                  db: Session = Depends(get_db),
                  current_user: User = Depends(get_current_user)):
    """Build/refresh this repo's code index (owner only). Runs in the background; unchanged
    files are skipped by hash. Requires the GitHub App connected + the repo linked."""
    repository = _repo_or_404(owner, repo, db, current_user)
    if repository.owner_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Repository owner only")
    background.add_task(code_index.run_index_repo, str(repository.id))
    return {"status": "scheduled", "repository": f"{owner}/{repo}"}


@router.get("/search")
async def search(owner: str, repo: str, q: str = Query(..., min_length=1),
                 limit: int = Query(10, ge=1, le=50),
                 db: Session = Depends(get_db),
                 current_user: User = Depends(get_current_user_or_api_key)):
    """Hybrid (vector + FTS) code search over this repo's index. Agent-accessible."""
    repository = _repo_or_404(owner, repo, db, current_user)
    results = code_index.search(db, query=q, repository_id=repository.id, limit=limit)
    return {"query": q, "results": results}
