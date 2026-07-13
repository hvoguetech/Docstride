"""Group hierarchy subtree rollup — regression tests for atlas #229.

A group's ``issue_count`` and its ``/issues?include_descendants=true`` must roll up the
whole subtree (issues attached to the group OR any descendant), deduped; a move must
re-path the moved group's descendants. Runs against the shared dev Postgres via the
``client``/``db`` fixtures (skips cleanly when Postgres is unreachable, per conftest).
"""
from __future__ import annotations

import uuid

from app.models.group import Group
from app.models.issue import issue_group_table


def _base(owner, repo) -> str:
    return f"/api/v1/repos/{owner.username}/{repo.name}/groups"


def _attach(db, issue, group_id) -> None:
    """Attach an issue to a group via the many-to-many association."""
    db.execute(issue_group_table.insert().values(
        issue_id=issue.id, group_id=uuid.UUID(str(group_id))))
    db.flush()


def _seg(group_id) -> str:
    return str(group_id).replace("-", "_")


def test_issue_count_and_include_descendants_roll_up_subtree(
    client, owner, repo, make_issue, db
):
    base = _base(owner, repo)
    parent_id = client.post(base, json={"name": "Parent"}).json()["id"]
    child_id = client.post(base, json={"name": "Child", "parent_id": parent_id}).json()["id"]

    # Issue lives on the CHILD only.
    issue = make_issue()
    _attach(db, issue, child_id)

    # list_groups: the parent rolls up the child's issue; child_count is the direct child.
    groups = {g["id"]: g for g in client.get(base).json()["groups"]}
    assert groups[parent_id]["issue_count"] == 1
    assert groups[parent_id]["child_count"] == 1
    assert groups[child_id]["issue_count"] == 1

    # get_group (single) rolls up too.
    assert client.get(f"{base}/{parent_id}").json()["issue_count"] == 1

    # get_group_issues: descendants included only when asked.
    with_desc = client.get(
        f"{base}/{parent_id}/issues", params={"include_descendants": "true"}).json()
    assert [i["id"] for i in with_desc] == [str(issue.id)]
    assert client.get(f"{base}/{parent_id}/issues").json() == []   # direct-only ⇒ empty
    direct_child = client.get(f"{base}/{child_id}/issues").json()
    assert [i["id"] for i in direct_child] == [str(issue.id)]


def test_subtree_issue_count_is_distinct(client, owner, repo, make_issue, db):
    base = _base(owner, repo)
    parent_id = client.post(base, json={"name": "P"}).json()["id"]
    child_id = client.post(base, json={"name": "C", "parent_id": parent_id}).json()["id"]

    # Same issue on BOTH parent and child — must be counted / returned once.
    issue = make_issue()
    _attach(db, issue, parent_id)
    _attach(db, issue, child_id)

    groups = {g["id"]: g for g in client.get(base).json()["groups"]}
    assert groups[parent_id]["issue_count"] == 1
    with_desc = client.get(
        f"{base}/{parent_id}/issues", params={"include_descendants": "true"}).json()
    assert len(with_desc) == 1


def test_move_repaths_descendants(client, owner, repo, db):
    base = _base(owner, repo)
    parent_id = client.post(base, json={"name": "P"}).json()["id"]
    child_id = client.post(base, json={"name": "C", "parent_id": parent_id}).json()["id"]
    grandchild_id = client.post(
        base, json={"name": "G", "parent_id": child_id}).json()["id"]

    # Move the child to the root — its subtree (the grandchild) must be re-pathed.
    resp = client.patch(f"{base}/{child_id}/move", json={"parent_id": None, "position": 0})
    assert resp.status_code == 200

    db.expire_all()
    child = db.query(Group).filter(Group.id == uuid.UUID(child_id)).first()
    grandchild = db.query(Group).filter(Group.id == uuid.UUID(grandchild_id)).first()
    assert str(child.path) == _seg(child_id)                                   # now a root
    assert str(grandchild.path) == f"{_seg(child_id)}.{_seg(grandchild_id)}"   # re-rooted
