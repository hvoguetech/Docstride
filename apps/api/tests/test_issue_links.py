"""Unified issue linking — related (undirected) + blocks + parent, read via one endpoint.

The 'related' type completes the IssueDependency edge model (blocks|parent|related); this
covers the generic see-also link plus the unified GET /issues/{n}/links view that a
'Linked issues' panel / report consumes.

Real-Postgres savepoint harness (conftest.py).
"""


def _base(repo, n):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/issues/{n}"


def _nums(links, key):
    return [x["number"] for x in links[key]]


def test_related_link_is_undirected_and_idempotent(client, db, repo, make_issue):
    a, b = make_issue(), make_issue()
    r = client.post(f"{_base(repo, a.number)}/links",
                    json={"target_issue_number": b.number, "type": "related"})
    assert r.status_code == 201, r.text
    # idempotent — a second identical link is a no-op, not a duplicate edge
    assert client.post(f"{_base(repo, a.number)}/links",
                       json={"target_issue_number": b.number, "type": "related"}).status_code == 201

    la = client.get(f"{_base(repo, a.number)}/links").json()
    lb = client.get(f"{_base(repo, b.number)}/links").json()
    assert b.number in _nums(la, "related")   # visible from a
    assert a.number in _nums(lb, "related")   # and from b (undirected)
    assert len(lb["related"]) == 1            # only one edge stored


def test_blocks_link_shows_on_both_sides(client, db, repo, make_issue):
    a, b = make_issue(), make_issue()
    # a blocks b
    r = client.post(f"{_base(repo, a.number)}/links",
                    json={"target_issue_number": b.number, "type": "blocks"})
    assert r.status_code == 201, r.text
    la = client.get(f"{_base(repo, a.number)}/links").json()
    lb = client.get(f"{_base(repo, b.number)}/links").json()
    assert b.number in _nums(la, "blocks")       # a blocks b
    assert a.number in _nums(lb, "blocked_by")   # b is blocked by a


def test_parent_link_shows_hierarchy(client, db, repo, make_issue):
    child, parent = make_issue(), make_issue()
    r = client.post(f"{_base(repo, child.number)}/links",
                    json={"target_issue_number": parent.number, "type": "parent"})
    assert r.status_code == 201, r.text
    lc = client.get(f"{_base(repo, child.number)}/links").json()
    lp = client.get(f"{_base(repo, parent.number)}/links").json()
    assert lc["parent"]["number"] == parent.number
    assert child.number in _nums(lp, "children")


def test_self_link_rejected(client, db, repo, make_issue):
    a = make_issue()
    r = client.post(f"{_base(repo, a.number)}/links",
                    json={"target_issue_number": a.number, "type": "related"})
    assert r.status_code == 400, r.text


def test_remove_related_link(client, db, repo, make_issue):
    a, b = make_issue(), make_issue()
    client.post(f"{_base(repo, a.number)}/links",
                json={"target_issue_number": b.number, "type": "related"})
    d = client.delete(f"{_base(repo, a.number)}/links/{b.number}?type=related")
    assert d.status_code == 200, d.text
    assert d.json()["removed"] == 1
    assert client.get(f"{_base(repo, b.number)}/links").json()["related"] == []
