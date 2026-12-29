"""Issue IDs (DP-9) and project identifiers.

GET /repo-identifiers/suggest?name=Cloud Platforms[&workspace_id=…][&repository_id=…][&identifier=CP]
    {"suggestion": "CP", "identifier": "CP", "valid": true, "available": true, "in_use": false}
    The suggestion from a name, and whether a typed identifier is valid and free (for the New project dialog and
    project settings). ``repository_id`` excludes that project itself (when renaming).

GET /issue-keys/{key}            e.g. /issue-keys/DP-9
    {"owner": "alice", "repo": "demo-project", "number": 9, "identifier": "DP-9"}
    Finds an issue by ID — old identifiers too — among projects the user can open. 404 if none; 409 with the choices
    if two projects the user can see share the identifier (different workspaces).
"""
import uuid
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..middleware.auth import get_current_user_or_api_key
from ..models.issue import Issue
from ..models.user import User
from ..services import repo_identifier as rid

suggest_router = APIRouter()
keys_router = APIRouter()


@suggest_router.get("/suggest")
async def suggest_identifier(name: str = Query("", max_length=100), workspace_id: Optional[uuid.UUID] = None,
                             repository_id: Optional[uuid.UUID] = None, identifier: Optional[str] = None,
                             db: Session = Depends(get_db),
                             current_user: User = Depends(get_current_user_or_api_key)) -> Any:
    owner_id = current_user.id
    if repository_id is not None:  # renaming: check in the project's own scope
        from ..models.repository import Repository
        repo = db.get(Repository, repository_id)
        if repo is not None:
            workspace_id, owner_id = repo.workspace_id, repo.owner_id
    suggestion = rid.suggest(db, name, workspace_id=workspace_id, owner_id=owner_id, exclude_repo_id=repository_id)
    ident = rid.normalize(identifier) if identifier is not None else suggestion
    valid = rid.is_valid(ident)
    in_use = rid.taken(db, ident, workspace_id=workspace_id, owner_id=owner_id,
                       exclude_repo_id=repository_id) if valid else False
    return {"suggestion": suggestion, "identifier": ident, "valid": valid, "available": valid and not in_use,
            "in_use": in_use}


@keys_router.get("/{key}")
async def find_issue_by_key(key: str, db: Session = Depends(get_db),
                            current_user: User = Depends(get_current_user_or_api_key)) -> Any:
    m = rid.KEY_RE.fullmatch(key.strip())
    if not m:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not an issue ID")
    ident, number = m.group(1), int(m.group(2))
    from .issues import get_repository_or_404
    found = []
    for repo in rid.find_repositories(db, ident):
        try:
            get_repository_or_404(repo.owner.username, repo.name, db, current_user)  # access check
        except HTTPException:
            continue
        issue = db.query(Issue).filter(Issue.repository_id == repo.id, Issue.number == number).first()
        if issue is not None:
            found.append({"owner": repo.owner.username, "repo": repo.name, "number": number,
                          "identifier": rid.issue_key(repo.identifier, number), "title": issue.title})
    if not found:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"No issue {key.upper()} you can open")
    if len(found) > 1:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail={"message": f"{key.upper()} exists in more than one project", "choices": found})
    return found[0]


# ── Project addresses: /demo-project/issues ─────────────────────────────────────────────────────────────────────
# The web app addresses a project by its name alone. Names are unique per owner, not everywhere, so this returns
# every project with that name the user can open (usually one). The web app uses the short address only when the
# name is unique for that user, and asks which one otherwise.
names_router = APIRouter()


@names_router.get("/{name}")
async def find_projects_by_name(name: str, db: Session = Depends(get_db),
                                current_user: User = Depends(get_current_user_or_api_key)) -> Any:
    from ..models.repository import Repository
    from .issues import get_repository_or_404
    out = []
    for repo in db.query(Repository).filter(Repository.name == name).order_by(Repository.created_at).limit(20).all():
        try:
            get_repository_or_404(repo.owner.username, repo.name, db, current_user)  # access check
        except HTTPException:
            continue
        out.append({"owner": repo.owner.username, "repo": repo.name, "identifier": repo.identifier,
                    "workspace_id": str(repo.workspace_id) if repo.workspace_id else None})
    return {"projects": out}
