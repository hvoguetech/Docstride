"""Group API routes for hierarchical issue organization."""

from typing import List
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from sqlalchemy import func, text

from ..core.database import get_db
from ..core.access import ensure_repo_access
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..models.user import User
from ..models.repository import Repository
from ..models.group import Group
from ..models.issue import Issue, issue_group_table
from ..schemas.group import (
    GroupCreate,
    GroupUpdate,
    GroupMove,
    GroupResponse,
    GroupTreeNode,
    GroupListResponse
)

router = APIRouter()


def get_repository_or_404(owner: str, repo: str, db: Session, current_user: User) -> Repository:
    """Get repository and check permissions."""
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

    return repository


def compute_group_path(group: Group, db: Session) -> str:
    """Compute the ltree path for a group."""
    if group.parent_id is None:
        return str(group.id).replace('-', '_')

    parent = db.query(Group).filter(Group.id == group.parent_id).first()
    if not parent:
        return str(group.id).replace('-', '_')

    return f"{parent.path}.{str(group.id).replace('-', '_')}"


# ── Subtree helpers (hierarchy rollup) ──────────────────────────────────────
# Groups form a tree (parent_id + ltree path). "Issues in a group" and the group's
# issue_count are SUBTREE rollups: a group owns everything attached to it or any of
# its descendants. We resolve the subtree by walking parent_id (not the ltree path):
# parent_id is authoritative even mid-move, when a move is actively rewriting paths.

def _children_map(db: Session, repository_id) -> dict:
    """parent_id -> [child group id] for the whole repo (one query)."""
    out: dict = {}
    for gid, pid in db.query(Group.id, Group.parent_id).filter(
            Group.repository_id == repository_id).all():
        out.setdefault(pid, []).append(gid)
    return out


def _subtree_ids(root_id, children: dict) -> set:
    """All group ids in root_id's subtree (root + transitive children)."""
    out: set = set()
    stack = [root_id]
    while stack:
        gid = stack.pop()
        if gid in out:
            continue
        out.add(gid)
        stack.extend(children.get(gid, ()))
    return out


def _direct_issue_ids(db: Session, repository_id) -> dict:
    """group_id -> set(issue_id) directly attached, for the whole repo."""
    group_ids = [r[0] for r in db.query(Group.id).filter(
        Group.repository_id == repository_id).all()]
    out: dict = {}
    if group_ids:
        for gid, iid in db.query(
                issue_group_table.c.group_id, issue_group_table.c.issue_id).filter(
                issue_group_table.c.group_id.in_(group_ids)).all():
            out.setdefault(gid, set()).add(iid)
    return out


def _subtree_issue_count(root_id, children: dict, direct: dict) -> int:
    """Count of DISTINCT issues attached anywhere in a group's subtree."""
    ids: set = set()
    for gid in _subtree_ids(root_id, children):
        ids |= direct.get(gid, set())
    return len(ids)


def update_descendant_paths(group: Group, db: Session):
    """Recompute ltree paths for a group's whole subtree after a move.

    Descendants are located via parent_id — the ltree path is being rewritten here,
    so it can't be used to find them. Each path is rebuilt from the id chain up to the
    root, so recompute order doesn't matter."""
    children = _children_map(db, group.repository_id)
    for gid in _subtree_ids(group.id, children):
        descendant = db.query(Group).filter(Group.id == gid).first()
        if not descendant:
            continue
        path_parts = []
        current = descendant
        while current:
            path_parts.insert(0, str(current.id).replace('-', '_'))
            current = (db.query(Group).filter(Group.id == current.parent_id).first()
                       if current.parent_id else None)
        descendant.path = '.'.join(path_parts)


@router.get("", response_model=GroupListResponse)
async def list_groups(
    owner: str,
    repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key)
):
    """List all groups in a repository (flat list)."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    # Get groups with computed counts
    groups = db.query(Group)\
        .filter(Group.repository_id == repository.id)\
        .order_by(Group.path)\
        .all()

    # Build the tree + membership once, then roll counts up the subtree (3 queries
    # total instead of ~2 per group, and issue_count now includes descendants).
    children = _children_map(db, repository.id)
    direct = _direct_issue_ids(db, repository.id)

    group_responses = []
    for group in groups:
        group_data = GroupResponse.from_orm(group)
        group_data.child_count = len(children.get(group.id, ()))
        group_data.issue_count = _subtree_issue_count(group.id, children, direct)
        group_responses.append(group_data)

    return GroupListResponse(
        groups=group_responses,
        total=len(group_responses)
    )


@router.get("/tree", response_model=List[GroupTreeNode])
async def get_groups_tree(
    owner: str,
    repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Get groups as a nested tree structure."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    # Get all groups ordered by path
    groups = db.query(Group)\
        .filter(Group.repository_id == repository.id)\
        .order_by(Group.path)\
        .all()

    # Membership + tree once; counts are subtree rollups (see list_groups).
    children_map = _children_map(db, repository.id)
    direct = _direct_issue_ids(db, repository.id)

    # Build tree structure
    group_dict = {}
    root_groups = []

    for group in groups:
        group_node = GroupTreeNode.from_orm(group)
        group_node.child_count = len(children_map.get(group.id, ()))
        group_node.issue_count = _subtree_issue_count(group.id, children_map, direct)
        group_node.children = []

        group_dict[group.id] = group_node

        if group.parent_id is None:
            root_groups.append(group_node)
        else:
            parent = group_dict.get(group.parent_id)
            if parent:
                parent.children.append(group_node)

    return root_groups


@router.post("", response_model=GroupResponse, status_code=status.HTTP_201_CREATED)
async def create_group(
    owner: str,
    repo: str,
    group_data: GroupCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Create a new group."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    # Validate parent if specified
    parent = None
    if group_data.parent_id:
        parent = db.query(Group).filter(
            Group.id == group_data.parent_id,
            Group.repository_id == repository.id
        ).first()
        if not parent:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Parent group not found"
            )

    # Create group with temporary path
    group_dict = group_data.dict()
    group = Group(
        **group_dict,
        repository_id=repository.id,
        path=""  # Will be set after we get the ID
    )

    db.add(group)
    db.flush()  # Get the ID

    # Compute and set the correct path
    group.path = compute_group_path(group, db)
    db.commit()
    db.refresh(group)

    return GroupResponse.from_orm(group)


@router.get("/{group_id}", response_model=GroupResponse)
async def get_group(
    owner: str,
    repo: str,
    group_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Get a group with computed counts."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    group = db.query(Group).filter(
        Group.id == group_id,
        Group.repository_id == repository.id
    ).first()

    if not group:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Group not found"
        )

    # Computed counts — issue_count is the subtree rollup (group + all descendants).
    children = _children_map(db, repository.id)
    direct = _direct_issue_ids(db, repository.id)

    group_data = GroupResponse.from_orm(group)
    group_data.child_count = len(children.get(group.id, ()))
    group_data.issue_count = _subtree_issue_count(group.id, children, direct)

    return group_data


@router.patch("/{group_id}", response_model=GroupResponse)
async def update_group(
    owner: str,
    repo: str,
    group_id: str,
    group_data: GroupUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Update a group."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    group = db.query(Group).filter(
        Group.id == group_id,
        Group.repository_id == repository.id
    ).first()

    if not group:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Group not found"
        )

    # Update fields
    update_dict = group_data.dict(exclude_unset=True)
    for field, value in update_dict.items():
        setattr(group, field, value)

    db.commit()
    db.refresh(group)

    return GroupResponse.from_orm(group)


@router.patch("/{group_id}/move", response_model=GroupResponse)
async def move_group(
    owner: str,
    repo: str,
    group_id: str,
    move_data: GroupMove,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Move a group to a new parent."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    group = db.query(Group).filter(
        Group.id == group_id,
        Group.repository_id == repository.id
    ).first()

    if not group:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Group not found"
        )

    # Validate new parent if specified
    if move_data.parent_id:
        # Check parent exists
        parent = db.query(Group).filter(
            Group.id == move_data.parent_id,
            Group.repository_id == repository.id
        ).first()
        if not parent:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Parent group not found"
            )

        # Check for cycles - the new parent cannot be a descendant of this group
        if str(parent.path).startswith(str(group.path)):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot move group under its own descendant (would create cycle)"
            )

    # Update parent and position
    group.parent_id = move_data.parent_id
    group.position = move_data.position

    # Recompute path
    group.path = compute_group_path(group, db)

    # Update paths for all descendants
    update_descendant_paths(group, db)

    db.commit()
    db.refresh(group)

    return GroupResponse.from_orm(group)


@router.delete("/{group_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_group(
    owner: str,
    repo: str,
    group_id: str,
    cascade: bool = False,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Delete a group."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    group = db.query(Group).filter(
        Group.id == group_id,
        Group.repository_id == repository.id
    ).first()

    if not group:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Group not found"
        )

    # Check if group has children
    children = db.query(Group).filter(Group.parent_id == group.id).all()

    if children and not cascade:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Group has children. Use ?cascade=true to delete with children or move children first."
        )

    if cascade:
        # Delete with cascade (children will be deleted via foreign key constraint)
        db.delete(group)
    else:
        # Move children to this group's parent
        for child in children:
            child.parent_id = group.parent_id
            child.path = compute_group_path(child, db)
            update_descendant_paths(child, db)

        db.delete(group)

    db.commit()


@router.get("/{group_id}/issues")
async def get_group_issues(
    owner: str,
    repo: str,
    group_id: str,
    include_descendants: bool = False,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Get issues in a group."""
    repository = get_repository_or_404(owner, repo, db, current_user)

    group = db.query(Group).filter(
        Group.id == group_id,
        Group.repository_id == repository.id
    ).first()

    if not group:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Group not found"
        )

    if include_descendants:
        # This group + every descendant (parent_id walk over the repo's groups).
        group_ids = _subtree_ids(group.id, _children_map(db, repository.id))
    else:
        group_ids = {group.id}

    # distinct(): an issue attached to several groups in the subtree returns once.
    issues = (
        db.query(Issue)
        .join(Issue.groups)
        .filter(Group.id.in_(group_ids))
        .distinct()
        .all()
    )

    # Return using existing issue schema
    from ..schemas.issue import IssueResponse
    return [IssueResponse.from_orm(issue) for issue in issues]