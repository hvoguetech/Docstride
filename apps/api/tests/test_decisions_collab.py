"""Decision collaboration API — author / decide / own / approve (decision-graph plan, Increment 1).

The `client` fixture authenticates as `owner`, who owns `repo` (so it's an accessible scope)."""


def _create(client, repo, **over):
    body = {"prompt": "Who can change the refund threshold?", "header": "Threshold owner",
            "options": [{"label": "Admins only"}, {"label": "Finance role"}],
            "repository_id": str(repo.id)}
    body.update(over)
    return client.post("/api/v1/decisions", json=body)


def test_create_decide_get_reopen(client, db, repo, owner):
    r = _create(client, repo, owner_username=owner.username)
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["status"] == "pending" and d["source"] == "manual"
    assert d["owner_username"] == owner.username
    did = d["id"]

    r = client.get(f"/api/v1/decisions/{did}")
    assert r.status_code == 200
    assert r.json()["prompt"].startswith("Who can change")

    r = client.post(f"/api/v1/decisions/{did}/decide",
                    json={"labels": ["Finance role"], "rationale": "Least privilege"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["status"] == "decided"
    assert d["chosen"]["labels"] == ["Finance role"]
    assert d["decided_by_username"] == owner.username
    assert d["rationale"] == "Least privilege"

    r = client.post(f"/api/v1/decisions/{did}/reopen")
    assert r.status_code == 200
    d = r.json()
    assert d["status"] == "pending" and d["decided_by"] is None


def test_owner_and_stakeholder_approvals(client, db, repo, owner, make_user):
    other = make_user(user_type="human")
    did = _create(client, repo).json()["id"]

    # assign a different owner
    r = client.post(f"/api/v1/decisions/{did}/assign-owner", json={"owner_username": other.username})
    assert r.status_code == 200
    assert r.json()["owner_username"] == other.username

    # the caller approves — one verdict per user
    r = client.post(f"/api/v1/decisions/{did}/approvals", json={"status": "approved", "comment": "LGTM"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["approved_count"] == 1 and d["changes_requested_count"] == 0
    assert d["approvals"][0]["user_username"] == owner.username
    assert d["approvals"][0]["status"] == "approved"

    # re-voting UPDATES the same row (no duplicate)
    r = client.post(f"/api/v1/decisions/{did}/approvals", json={"status": "changes_requested"})
    d = r.json()
    assert len(d["approvals"]) == 1
    assert d["approved_count"] == 0 and d["changes_requested_count"] == 1


def test_create_requires_scope(client):
    r = client.post("/api/v1/decisions", json={"prompt": "no scope"})
    assert r.status_code == 422


def test_unknown_owner_rejected(client, repo):
    r = _create(client, repo, owner_username="nobody-does-not-exist")
    assert r.status_code == 422


def test_invalid_approval_status_rejected(client, repo):
    did = _create(client, repo).json()["id"]
    r = client.post(f"/api/v1/decisions/{did}/approvals", json={"status": "maybe"})
    assert r.status_code == 422
