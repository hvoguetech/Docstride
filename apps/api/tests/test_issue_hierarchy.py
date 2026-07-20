"""The issue detail API exposes parent/child hierarchy edges.

Epic breakdown (create_task with parent_task_id / decompose) records the parent as an
``issue_dependencies`` row of type='parent' (issue_id=child, depends_on=parent). Those
edges existed but no read endpoint surfaced them, so an agent couldn't see the tree from a
`get_issue`. These tests pin that the detail response now carries `parent` and `children`.
"""

from app.models.issue import IssueState
from app.services import issue_graph


def _detail_url(repo, owner, number):
    return f"/api/v1/repos/{owner.username}/{repo.name}/issues/{number}"


def _parent_edge(db, child, parent):
    issue_graph.add_dependency(db, child.id, parent.id, type="parent")
    db.flush()


def test_child_detail_exposes_parent(client, db, repo, owner, make_issue):
    epic = make_issue()
    epic.type = "epic"
    child = make_issue()
    _parent_edge(db, child, epic)

    resp = client.get(_detail_url(repo, owner, child.number))
    assert resp.status_code == 200, resp.text
    body = resp.json()

    assert body["parent"] is not None
    assert body["parent"]["number"] == epic.number
    assert body["parent"]["title"] == epic.title
    assert body["parent"]["type"] == "epic"
    assert body["children"] == []


def test_epic_detail_lists_children_ordered(client, db, repo, owner, make_issue):
    epic = make_issue()
    # Create children out of number order to prove get_children sorts by number.
    child_b = make_issue()
    child_a = make_issue()
    _parent_edge(db, child_b, epic)
    _parent_edge(db, child_a, epic)

    resp = client.get(_detail_url(repo, owner, epic.number))
    assert resp.status_code == 200, resp.text
    body = resp.json()

    assert body["parent"] is None
    child_numbers = [c["number"] for c in body["children"]]
    assert child_numbers == sorted([child_a.number, child_b.number])
    assert {c["title"] for c in body["children"]} == {child_a.title, child_b.title}


def test_standalone_issue_has_no_edges(client, db, repo, owner, make_issue):
    solo = make_issue()

    resp = client.get(_detail_url(repo, owner, solo.number))
    assert resp.status_code == 200, resp.text
    body = resp.json()

    assert body["parent"] is None
    assert body["children"] == []


def test_list_endpoint_carries_parent_ref(client, db, repo, owner, make_issue):
    """The Issues list surfaces each child's ``parent`` (one batch query, no N+1) so the UI
    can render the epic→children tree; top-level issues carry ``parent: null``."""
    epic = make_issue()
    epic.type = "epic"
    child = make_issue()
    _parent_edge(db, child, epic)

    resp = client.get(f"/api/v1/repos/{owner.username}/{repo.name}/issues?state=all&limit=100")
    assert resp.status_code == 200, resp.text
    by_number = {i["number"]: i for i in resp.json()["issues"]}

    assert by_number[child.number]["parent"] is not None
    assert by_number[child.number]["parent"]["number"] == epic.number
    assert by_number[epic.number]["parent"] is None


def test_get_parent_helper_returns_none_for_top_level(db, make_issue):
    epic = make_issue()
    child = make_issue()
    _parent_edge(db, child, epic)

    assert issue_graph.get_parent(db, child.id).id == epic.id
    assert issue_graph.get_parent(db, epic.id) is None
