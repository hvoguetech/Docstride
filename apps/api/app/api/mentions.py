"""Repo-scoped @mention autosuggest (atlas #150).

Mounted at /repos/{owner}/{repo}/mentions. Powers the @-autocomplete in comment boxes:
prefix-search the repo's workspace members (+ owner) so authors can pick who to notify.
The notify pipeline itself already exists (services.mentions.sync_mentions on save, #149/#154).
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..core.access import ensure_repo_access
from ..middleware.auth import get_current_user_or_api_key
from ..models.user import User
from ..models.repository import Repository

router = APIRouter()


def _get_repo(owner: str, repo: str, db: Session, user: User) -> Repository:
    repository = (
        db.query(Repository)
        .join(User, Repository.owner_id == User.id)
        .filter(User.username == owner, Repository.name == repo)
        .first()
    )
    if not repository:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")
    ensure_repo_access(repository, user, db)
    return repository


@router.get("/suggest")
async def suggest_mentions(
    owner: str,
    repo: str,
    q: str = "",
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Prefix-search mentionable people (repo's workspace members + owner). Returns
    {users: [{username, avatar_url, user_type}]}, capped."""
    from ..services import mentions
    repository = _get_repo(owner, repo, db, current_user)
    return {"users": mentions.suggest_mentionable(db, repository, q=q)}
