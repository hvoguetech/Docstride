"""Repository API routes."""

from datetime import datetime, timedelta, timezone
from typing import List
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session
from sqlalchemy import and_, case, func, or_

from ..core.database import get_db
from ..core.access import ensure_repo_access, ensure_workspace_full_access, listable_repo_ids_for_user
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..models.user import User
from ..models.repository import Repository, RepositoryMember
from ..models.issue import Issue, IssueState, Milestone, issue_assignee_table
from ..models.release import Release, ReleaseState
from ..models.workspace import Workspace
from ..rbac.enforcer import get_workspace_members
from ..schemas.repository import (
    RepositoryCreate,
    RepositoryUpdate,
    RepositoryResponse,
    RepositoryListResponse
)

router = APIRouter()


@router.get("", response_model=RepositoryListResponse)
async def list_repositories(
    skip: int = 0,
    limit: int = 50,
    search: str = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """List repositories accessible to the current user."""
    query = db.query(Repository)

    # Filter by search term if provided
    if search:
        query = query.filter(
            or_(
                Repository.name.ilike(f"%{search}%"),
                Repository.description.ilike(f"%{search}%")
            )
        )

    # Role-aware visibility: repos the user owns + explicit grants + every repo in a workspace
    # where they own it or hold a full-access role (owner/admin/agent). Confined roles
    # (user/customer) see only owned + assigned. Mirrors ensure_repo_access — so a workspace
    # admin/agent who owns no repo and has no explicit grant still sees the workspace's projects
    # (the previous owner-OR-member-only filter hid every project from them).
    visible_ids = listable_repo_ids_for_user(db, current_user)
    query = query.filter(Repository.id.in_(visible_ids) if visible_ids else False)

    total = query.count()
    repositories = query.offset(skip).limit(limit).all()

    return RepositoryListResponse(
        repositories=[RepositoryResponse.from_orm(repo) for repo in repositories],
        total=total,
        skip=skip,
        limit=limit
    )


@router.get("/overview")
async def repositories_overview(
    days: int = Query(7, ge=1, le=365),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """What the Dashboard shows per project, in a handful of grouped queries:

    - ``open`` / ``closed`` / ``closed_recent`` (closed in the last ``days``) / ``updated_recent``
      issue counts, and ``closed_by_day`` — issues closed on each of the last ``days`` days, oldest
      first (the card's trend line);
    - ``next_release`` — the soonest planned / in-progress release still ahead ({name, target_date});
    - ``overdue`` — the most overdue open milestone or unreleased release ({kind, name, days});
    - ``people`` — up to four assignees of its open issues (usernames);
    - ``last_activity`` — the later of the project's own update and its latest issue change.

    Plus workspace totals, with the previous window of the same length for "vs last period".
    Visibility is the same as ``GET /repos`` (``listable_repo_ids_for_user``). Agent-run figures
    come from the runs analytics endpoints, so they aren't repeated here."""
    now = datetime.now(timezone.utc)
    since = now - timedelta(days=days)
    prev_since = since - timedelta(days=days)

    visible_ids = listable_repo_ids_for_user(db, current_user)
    totals = {"open": 0, "closed": 0, "closed_recent": 0, "closed_previous": 0}
    if not visible_ids:
        return {"window_days": days, "repos": [], "totals": totals}

    is_closed = Issue.state == IssueState.CLOSED
    # Issues closed before closed_at was recorded on every path fall back to their last update.
    closed_when = func.coalesce(Issue.closed_at, Issue.updated_at)
    rows = (
        db.query(
            Issue.repository_id.label("rid"),
            func.count(case((Issue.state == IssueState.OPEN, 1))).label("open"),
            func.count(case((is_closed, 1))).label("closed"),
            func.count(case((and_(is_closed, closed_when >= since), 1))).label("closed_recent"),
            func.count(case((and_(is_closed, closed_when >= prev_since, closed_when < since), 1))).label("closed_previous"),
            func.count(case((Issue.updated_at >= since, 1))).label("updated_recent"),
            func.max(func.greatest(Issue.updated_at, Issue.created_at)).label("last_issue_at"),
        )
        .filter(Issue.repository_id.in_(visible_ids))
        .group_by(Issue.repository_id)
        .all()
    )
    by_id = {r.rid: r for r in rows}

    # Issues closed per day in the window → each card's trend line.
    day = func.date_trunc("day", closed_when)
    per_day: dict = {}
    for rid, d, n in (
        db.query(Issue.repository_id, day, func.count())
        .filter(Issue.repository_id.in_(visible_ids), is_closed, closed_when >= since)
        .group_by(Issue.repository_id, day)
        .all()
    ):
        per_day.setdefault(rid, {})[d.date()] = int(n)
    today = now.date()
    window = [today - timedelta(days=i) for i in range(days - 1, -1, -1)]

    # The soonest release still ahead, and anything overdue (open milestone / unreleased release).
    unreleased = Release.state.in_([ReleaseState.PLANNED, ReleaseState.IN_PROGRESS])
    next_release: dict = {}
    for rel in (
        db.query(Release)
        .filter(Release.repository_id.in_(visible_ids), unreleased, Release.target_date >= now)
        .order_by(Release.target_date.asc())
        .all()
    ):
        next_release.setdefault(rel.repository_id, {"name": rel.name, "target_date": rel.target_date.isoformat()})
    overdue: dict = {}
    late = [
        ("milestone", m.repository_id, m.title, m.due_date)
        for m in db.query(Milestone).filter(
            Milestone.repository_id.in_(visible_ids), Milestone.state == IssueState.OPEN,
            Milestone.due_date.isnot(None), Milestone.due_date < now,
        )
    ] + [
        ("release", rel.repository_id, rel.name, rel.target_date)
        for rel in db.query(Release).filter(
            Release.repository_id.in_(visible_ids), unreleased,
            Release.target_date.isnot(None), Release.target_date < now,
        )
    ]
    for kind, rid, name, due in sorted(late, key=lambda x: x[3]):  # most overdue first
        overdue.setdefault(rid, {"kind": kind, "name": name, "days": max(1, (now - due).days)})

    # Who's on it: assignees of open issues, most-recently-updated first.
    people: dict = {}
    for rid, username in (
        db.query(Issue.repository_id, User.username)
        .join(issue_assignee_table, issue_assignee_table.c.issue_id == Issue.id)
        .join(User, User.id == issue_assignee_table.c.assignee_id)
        .filter(Issue.repository_id.in_(visible_ids), Issue.state == IssueState.OPEN)
        .order_by(Issue.updated_at.desc())
        .all()
    ):
        names = people.setdefault(rid, [])
        if username not in names and len(names) < 4:
            names.append(username)

    # Latest activity: the project's own update or its most recently created / edited issue, so a
    # new issue moves the project up the Dashboard's "recent projects".
    repo_updated = dict(
        db.query(Repository.id, Repository.updated_at).filter(Repository.id.in_(visible_ids)).all()
    )

    repos = []
    for rid in visible_ids:
        r = by_id.get(rid)
        stamps = [t for t in (repo_updated.get(rid), r.last_issue_at if r else None) if t is not None]
        item = {
            "id": str(rid),
            "open": int(r.open) if r else 0,
            "closed": int(r.closed) if r else 0,
            "closed_recent": int(r.closed_recent) if r else 0,
            "updated_recent": int(r.updated_recent) if r else 0,
            "closed_by_day": [per_day.get(rid, {}).get(d, 0) for d in window],
            "next_release": next_release.get(rid),
            "overdue": overdue.get(rid),
            "people": people.get(rid, []),
            "last_activity": max(stamps).isoformat() if stamps else None,
        }
        repos.append(item)
        for k in ("open", "closed", "closed_recent"):
            totals[k] += item[k]
        totals["closed_previous"] += int(r.closed_previous) if r else 0
    return {"window_days": days, "repos": repos, "totals": totals}


@router.post("", response_model=RepositoryResponse, status_code=status.HTTP_201_CREATED)
async def create_repository(
    repository_data: RepositoryCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Create a new repository."""

    # Check if repository name already exists for this user
    existing = db.query(Repository).filter(
        Repository.owner_id == current_user.id,
        Repository.name == repository_data.name
    ).first()

    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Repository with this name already exists"
        )

    # If a workspace is requested, the creator must have full access to it (so a repo
    # can't be slipped into a workspace the user can't administer). The repo is still
    # owned by the creator, but becomes visible to every full-access member of the workspace.
    data = repository_data.dict()
    workspace_id = data.pop("workspace_id", None)
    if workspace_id is not None:
        ensure_workspace_full_access(db, workspace_id, current_user)

    # Issue-ID prefix (DP in DP-9): checked when given, otherwise suggested from the name.
    from ..services import repo_identifier as rid
    ident = rid.normalize(data.pop("identifier", None))
    if ident:
        if not rid.is_valid(ident):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                                detail="Identifier must be 2–6 letters or digits and start with a letter")
        if rid.taken(db, ident, workspace_id=workspace_id, owner_id=current_user.id):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                detail=f"Identifier {ident} is already taken. Try another.")
    else:
        ident = rid.suggest(db, repository_data.name, workspace_id=workspace_id, owner_id=current_user.id)

    # Create repository
    repository = Repository(
        **data,
        owner_id=current_user.id,
        workspace_id=workspace_id,
        identifier=ident,
    )
    db.add(repository)
    db.commit()
    db.refresh(repository)

    try:  # FGA placement: repo#owner (+ repo#workspace when in a workspace). No-op while off.
        from ..rbac import fga
        slug = None
        if repository.workspace_id:
            w = db.query(Workspace).filter(Workspace.id == repository.workspace_id).first()
            slug = w.slug if w else None
        fga.set_repo_placement(repository.id, current_user.username, slug=slug)
    except Exception:
        pass

    return RepositoryResponse.from_orm(repository)


@router.get("/{owner}/{repo}", response_model=RepositoryResponse)
async def get_repository(
    owner: str,
    repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Get a repository by owner and name."""

    # Find the repository
    repository = db.query(Repository)\
        .join(User, Repository.owner_id == User.id)\
        .filter(User.username == owner, Repository.name == repo)\
        .first()

    if not repository:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Repository not found"
        )

    # Owner, full-access roles, or an assigned confined member may view it.
    ensure_repo_access(repository, current_user, db)

    return RepositoryResponse.from_orm(repository)


@router.get("/{owner}/{repo}/teams")
async def list_repo_workspace_teams(
    owner: str,
    repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Teams in this repo's workspace — used by the share dialog to offer team grantees.
    Empty when the repo isn't in a workspace."""
    from ..models.team import Team

    repository = (
        db.query(Repository).join(User, Repository.owner_id == User.id)
        .filter(User.username == owner, Repository.name == repo).first()
    )
    if not repository:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")
    ensure_repo_access(repository, current_user, db)
    if not repository.workspace_id:
        return []
    teams = db.query(Team).filter(Team.workspace_id == repository.workspace_id).order_by(Team.name).all()
    return [{"id": str(t.id), "name": t.name} for t in teams]


@router.get("/{owner}/{repo}/members")
async def list_repository_members(
    owner: str,
    repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Users assignable to issues in this repo, WITH ids — powers the assignee picker.

    Sourced from the repo owner + the repo's workspace team (workspace owner + RBAC
    members) + any repo-confined members (RepositoryMember). Returns
    ``[{id, username, avatar_url}]`` deduped and sorted by username.
    """
    repository = db.query(Repository)\
        .join(User, Repository.owner_id == User.id)\
        .filter(User.username == owner, Repository.name == repo)\
        .first()
    if not repository:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Repository not found"
        )
    ensure_repo_access(repository, current_user, db)
    users = member_users(db, repository)

    return [
        {
            "id": str(u.id),
            "username": u.username,
            "avatar_url": getattr(u, "avatar_url", None),
            "user_type": getattr(u, "user_type", "human"),
        }
        for u in users
    ]


def member_users(db: Session, repository) -> list:
    """The people (and agents) who can be assigned or subscribed in this repo: the repo owner, the repo's
    workspace owner and RBAC members, and repo-confined members. Deduped, sorted by username."""
    user_ids = {repository.owner_id}
    usernames: set[str] = set()

    if repository.workspace_id:
        ws = db.query(Workspace).filter(Workspace.id == repository.workspace_id).first()
        if ws is not None:
            if ws.owner_id:
                user_ids.add(ws.owner_id)
            for m in get_workspace_members(ws.slug):
                if m.get("username"):
                    usernames.add(m["username"])

    # Repo-confined members (user/customer roles granted directly on this repo).
    for (uid,) in db.query(RepositoryMember.user_id).filter(
        RepositoryMember.repository_id == repository.id
    ):
        user_ids.add(uid)

    conds = [User.id.in_(user_ids)]
    if usernames:
        conds.append(User.username.in_(usernames))
    users = db.query(User).filter(or_(*conds)).all()
    by_id = {u.id: u for u in users}
    return sorted(by_id.values(), key=lambda u: (u.username or "").lower())


@router.patch("/{owner}/{repo}", response_model=RepositoryResponse)
async def update_repository(
    owner: str,
    repo: str,
    repository_data: RepositoryUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Update a repository."""

    # Find the repository
    repository = db.query(Repository)\
        .join(User, Repository.owner_id == User.id)\
        .filter(User.username == owner, Repository.name == repo)\
        .first()

    if not repository:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Repository not found"
        )

    update_data = repository_data.dict(exclude_unset=True)
    from ..services import repo_identifier as rid

    # The identifier can be changed by the owner and by workspace owners and admins.
    if set(update_data) == {"identifier"} and repository.owner_id != current_user.id:
        from ..services.repo_statuses import can_manage
        if not can_manage(db, repository, current_user):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                                detail="Only the project owner or a workspace owner or admin can change its identifier")
    # Check permissions
    elif repository.owner_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only repository owner can update"
        )

    # Identifier: validate and check it's free where the project will live (also when moving workspaces).
    target_ws = update_data["workspace_id"] if "workspace_id" in update_data else repository.workspace_id
    old_ident = repository.identifier
    if "identifier" in update_data:
        new_ident = rid.normalize(update_data["identifier"])
        if not rid.is_valid(new_ident):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                                detail="Identifier must be 2–6 letters or digits and start with a letter")
        update_data["identifier"] = new_ident
    check_ident = update_data.get("identifier", repository.identifier)
    if check_ident and ("identifier" in update_data or "workspace_id" in update_data):
        if rid.taken(db, check_ident, workspace_id=target_ws, owner_id=repository.owner_id,
                     exclude_repo_id=repository.id):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                detail=f"Identifier {check_ident} is already taken. Try another.")

    # Update fields. Moving the repo INTO a workspace requires full access to that
    # workspace; detaching (workspace_id=null) is the owner's prerogative.
    # Renaming: the name is unique per owner, so say so plainly instead of letting the database's
    # unique constraint turn it into a 500. (Same name → nothing to check.)
    new_name = update_data.get("name")
    if new_name is not None and new_name != repository.name:
        taken = db.query(Repository.id).filter(
            Repository.owner_id == repository.owner_id,
            Repository.name == new_name,
            Repository.id != repository.id,
        ).first()
        if taken:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"You already have a project named '{new_name}'",
            )
    if update_data.get("workspace_id") is not None:
        ensure_workspace_full_access(db, update_data["workspace_id"], current_user)
    old_ws_id = repository.workspace_id
    for field, value in update_data.items():
        setattr(repository, field, value)
    # Keep the old identifier as an alias, so DP-9 links and commit messages still resolve.
    if old_ident and repository.identifier != old_ident:
        from ..models.repository import RepositoryIdentifierAlias
        if not db.query(RepositoryIdentifierAlias).filter_by(repository_id=repository.id, identifier=old_ident).first():
            db.add(RepositoryIdentifierAlias(repository_id=repository.id, identifier=old_ident))

    db.commit()
    db.refresh(repository)

    if "workspace_id" in update_data:
        try:  # keep the FGA repo#workspace tuple in sync on attach/detach (no-op while off)
            from ..rbac import fga
            new_ws_id = repository.workspace_id
            if old_ws_id and old_ws_id != new_ws_id:
                oldw = db.query(Workspace).filter(Workspace.id == old_ws_id).first()
                if oldw:
                    fga.write(deletes=[fga.Tuple(fga.ws(oldw.slug), "workspace", fga.repo(repository.id))])
            if new_ws_id:
                neww = db.query(Workspace).filter(Workspace.id == new_ws_id).first()
                if neww:
                    fga.set_repo_placement(repository.id, current_user.username, slug=neww.slug)
        except Exception:
            pass

    return RepositoryResponse.from_orm(repository)


@router.delete("/{owner}/{repo}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_repository(
    owner: str,
    repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Delete a repository."""

    # Find the repository
    repository = db.query(Repository)\
        .join(User, Repository.owner_id == User.id)\
        .filter(User.username == owner, Repository.name == repo)\
        .first()

    if not repository:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Repository not found"
        )

    # Check permissions
    if repository.owner_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only repository owner can delete"
        )

    # Delete repository (cascades to related entities)
    db.delete(repository)
    db.commit()

    return