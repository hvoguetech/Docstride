"""Reparent existing issues via POST /issues/{number}/parent (atlas #202).

Parent is an IssueDependency(type='parent'); this is the write side that create_task's
parent_task_id only did at creation. Single-parent replace; detach with null/0; cycles and
self-parent rejected.
"""

from app.services import issue_graph


def _url(owner, repo, number):
    return f"/api/v1/repos/{owner.username}/{repo.name}/issues/{number}/parent"


def test_set_parent(client, owner, repo, make_issue, db):
    epic = make_issue()
    child = make_issue()
    r = client.post(_url(owner, repo, child.number), json={"parent_issue_number": epic.number})
    assert r.status_code == 200, r.text
    assert r.json()["parent"]["number"] == epic.number
    p = issue_graph.get_parent(db, child.id)
    assert p is not None and p.id == epic.id


def test_reparent_replaces_single_parent(client, owner, repo, make_issue, db):
    epic_a = make_issue()
    epic_b = make_issue()
    child = make_issue()
    client.post(_url(owner, repo, child.number), json={"parent_issue_number": epic_a.number})
    r = client.post(_url(owner, repo, child.number), json={"parent_issue_number": epic_b.number})
    assert r.status_code == 200, r.text
    assert r.json()["parent"]["number"] == epic_b.number
    # exactly one parent (replaced, not accumulated)
    assert issue_graph.get_parent(db, child.id).id == epic_b.id


def test_detach_to_top_level(client, owner, repo, make_issue, db):
    epic = make_issue()
    child = make_issue()
    client.post(_url(owner, repo, child.number), json={"parent_issue_number": epic.number})
    r = client.post(_url(owner, repo, child.number), json={"parent_issue_number": None})
    assert r.status_code == 200, r.text
    assert r.json()["parent"] is None
    assert issue_graph.get_parent(db, child.id) is None


def test_self_parent_rejected(client, owner, repo, make_issue):
    child = make_issue()
    r = client.post(_url(owner, repo, child.number), json={"parent_issue_number": child.number})
    assert r.status_code == 400, r.text


def test_cycle_rejected(client, owner, repo, make_issue):
    a = make_issue()
    b = make_issue()
    # b's parent is a; making a's parent b would cycle.
    assert client.post(_url(owner, repo, b.number), json={"parent_issue_number": a.number}).status_code == 200
    r = client.post(_url(owner, repo, a.number), json={"parent_issue_number": b.number})
    assert r.status_code == 400, r.text


def test_parent_not_found(client, owner, repo, make_issue):
    child = make_issue()
    r = client.post(_url(owner, repo, child.number), json={"parent_issue_number": 999999})
    assert r.status_code == 404, r.text
