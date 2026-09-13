"""Type sets — a workspace's adopted group of document types (atlas — Types redesign).

A **type set** is the UI face of a Workflow (``services/workflows.WORKFLOWS``): the named group of
document types the workspace uses in **New Document**, with one **starred default** (preselected).

Resolution mirrors ``document_template`` / ``workflow_setting`` — DB over code default:

* If a workspace has ``type_set_memberships`` rows for a workflow, they ARE the set.
* Otherwise the effective set falls back to the workflow's code-default ``templates`` values, with
  the ``spec`` (else ``design``, else first) role as the default.

The first mutation **materializes** the code default into rows and then applies the change, so
add / remove / make-default always operate on a concrete, persisted set. Reads are guarded: if the
table is absent (pre-migration) they degrade to code defaults instead of raising.
"""

from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from . import workflows as wf


def _code_default(workflow_slug: str) -> tuple[list[str], Optional[str]]:
    """``(members, default_slug)`` from a workflow's built-in ``templates`` map (order-preserving,
    de-duplicated). Default = the ``spec`` role, else ``design``, else the first member."""
    w = wf.get_workflow(workflow_slug)
    templates: dict = w.get("templates", {}) or {}
    members: list[str] = []
    for slug in templates.values():
        if slug and slug not in members:
            members.append(slug)
    default = templates.get("spec") or templates.get("design") or (members[0] if members else None)
    return members, default


def _rows(db: Session, workspace, workflow_slug: str):
    from ..models.type_set_membership import TypeSetMembership
    return (db.query(TypeSetMembership)
            .filter(TypeSetMembership.workspace_id == workspace.id,
                    TypeSetMembership.workflow_slug == workflow_slug)
            .order_by(TypeSetMembership.sort_order, TypeSetMembership.created_at)
            .all())


def resolve_members(db: Optional[Session], workspace, workflow_slug: str) -> tuple[list[str], Optional[str]]:
    """``(members, default_slug)`` — the effective set for a workspace+workflow: DB rows if any,
    else the workflow's code default. Guarded so a missing table degrades to the code default."""
    if db is not None and workspace is not None:
        try:
            rows = _rows(db, workspace, workflow_slug)
        except Exception:
            try:
                db.rollback()
            except Exception:
                pass
            rows = []
        if rows:
            members = [r.category_slug for r in rows]
            default = next((r.category_slug for r in rows if r.is_default), members[0])
            return members, default
    return _code_default(workflow_slug)


def _materialize_if_empty(db: Session, workspace, workflow_slug: str, user_id) -> None:
    """On the first mutation, persist the code-default set as rows so add / remove / make-default
    have a concrete set to operate on. No-op once the workspace has rows for this workflow."""
    from ..models.type_set_membership import TypeSetMembership
    if _rows(db, workspace, workflow_slug):
        return
    members, default = _code_default(workflow_slug)
    for i, slug in enumerate(members):
        db.add(TypeSetMembership(
            workspace_id=workspace.id, workflow_slug=workflow_slug, category_slug=slug,
            is_default=(slug == default), sort_order=i, created_by_id=user_id))
    db.flush()


def add_member(db: Session, workspace, workflow_slug: str, category_slug: str, user_id) -> None:
    """Add a document type to a workspace's set (idempotent). Commits."""
    from ..models.type_set_membership import TypeSetMembership
    _materialize_if_empty(db, workspace, workflow_slug, user_id)
    existing = (db.query(TypeSetMembership)
                .filter(TypeSetMembership.workspace_id == workspace.id,
                        TypeSetMembership.workflow_slug == workflow_slug,
                        TypeSetMembership.category_slug == category_slug).first())
    if existing is None:
        n = len(_rows(db, workspace, workflow_slug))
        db.add(TypeSetMembership(
            workspace_id=workspace.id, workflow_slug=workflow_slug, category_slug=category_slug,
            is_default=False, sort_order=n, created_by_id=user_id))
    db.commit()


def remove_member(db: Session, workspace, workflow_slug: str, category_slug: str, user_id) -> None:
    """Remove a type from a workspace's set. If it was the default, promote the first remaining
    member so a set is never left without a default. Commits."""
    from ..models.type_set_membership import TypeSetMembership
    _materialize_if_empty(db, workspace, workflow_slug, user_id)
    row = (db.query(TypeSetMembership)
           .filter(TypeSetMembership.workspace_id == workspace.id,
                   TypeSetMembership.workflow_slug == workflow_slug,
                   TypeSetMembership.category_slug == category_slug).first())
    if row is None:
        db.commit()
        return
    was_default = row.is_default
    db.delete(row)
    db.flush()
    if was_default:
        remaining = _rows(db, workspace, workflow_slug)
        if remaining:
            remaining[0].is_default = True
    db.commit()


def set_default(db: Session, workspace, workflow_slug: str, category_slug: str, user_id) -> None:
    """Make a type the starred default for a set (adding it to the set first if needed). Clears any
    other default so exactly one remains. Commits."""
    from ..models.type_set_membership import TypeSetMembership
    _materialize_if_empty(db, workspace, workflow_slug, user_id)
    rows = _rows(db, workspace, workflow_slug)
    target = next((r for r in rows if r.category_slug == category_slug), None)
    if target is None:
        target = TypeSetMembership(
            workspace_id=workspace.id, workflow_slug=workflow_slug, category_slug=category_slug,
            sort_order=len(rows), created_by_id=user_id)
        db.add(target)
        db.flush()
    for r in rows:
        if r.is_default and r.category_slug != category_slug:
            r.is_default = False
    target.is_default = True
    db.commit()


def sets_overview(db: Optional[Session], workspace) -> dict:
    """Every set (workflow) with its resolved members + default + count, plus the active slug — the
    payload for the Types index "Active set" card and the "Change set" picker."""
    active_slug, _ = wf.resolve_active_slug(db, workspace=workspace)
    sets = []
    for w in wf.workflows_full():
        members, default = resolve_members(db, workspace, w["slug"])
        sets.append({
            "slug": w["slug"], "name": w["name"], "description": w.get("description", ""),
            "members": members, "default_slug": default, "count": len(members),
            "is_active": w["slug"] == active_slug,
        })
    return {"active_slug": active_slug, "sets": sets}
