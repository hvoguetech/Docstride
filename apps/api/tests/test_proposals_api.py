"""AI-PM Phase 1 — proposals governance API (atlas #361).

Exercises /proposals CRUD + the human-gated /decide via the client/db fixtures on dev Postgres.
The proposals table is created by migration 0055.
"""
import uuid

from app.models.proposal import Proposal
from app.models.repository import Repository, RepositoryVisibility


def _seed_repo(db, user) -> Repository:
    r = Repository(
        owner_id=user.id,
        name=f"repo_{uuid.uuid4().hex[:8]}",
        visibility=RepositoryVisibility.PRIVATE,
    )
    db.add(r)
    db.flush()
    return r


# ── create ──────────────────────────────────────────────────────────────────

def test_create_proposal_is_pending(client, repo, owner):
    resp = client.post("/api/v1/proposals", json={
        "kind": "decomposition_plan",
        "repository_id": str(repo.id),
        "payload": {"stories": 3},
        "rationale": "drafted from spec X",
    })
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["status"] == "pending"
    assert body["kind"] == "decomposition_plan"
    assert body["proposed_by"] == str(owner.id)
    assert body["decided_by"] is None
    assert body["decision_reason"] is None
    assert body["payload"] == {"stories": 3}


def test_create_rejects_unknown_kind(client, repo):
    resp = client.post("/api/v1/proposals", json={
        "kind": "not_a_kind", "repository_id": str(repo.id),
    })
    assert resp.status_code == 422


def test_create_requires_repo_or_workspace(client):
    resp = client.post("/api/v1/proposals", json={"kind": "roadmap_order"})
    assert resp.status_code == 422


def test_create_rejects_inaccessible_repo(client, db, make_user):
    other = make_user()
    other_repo = _seed_repo(db, other)
    resp = client.post("/api/v1/proposals", json={
        "kind": "decomposition_plan", "repository_id": str(other_repo.id),
    })
    assert resp.status_code == 404


# ── list ────────────────────────────────────────────────────────────────────

def test_list_scoped_to_accessible(client, db, repo, make_user):
    mine = client.post("/api/v1/proposals", json={
        "kind": "ac_finalization", "repository_id": str(repo.id),
    }).json()

    other = make_user()
    other_repo = _seed_repo(db, other)
    hidden = Proposal(repository_id=other_repo.id, kind="ac_finalization",
                      status="pending", proposed_by=other.id)
    db.add(hidden)
    db.flush()

    resp = client.get("/api/v1/proposals")
    assert resp.status_code == 200
    ids = {p["id"] for p in resp.json()}
    assert mine["id"] in ids
    assert str(hidden.id) not in ids


def test_list_filters_by_status(client, repo):
    client.post("/api/v1/proposals", json={
        "kind": "blocker_answer", "repository_id": str(repo.id),
    })
    resp = client.get("/api/v1/proposals", params={"status": "pending"})
    assert resp.status_code == 200
    assert all(p["status"] == "pending" for p in resp.json())
    assert client.get("/api/v1/proposals", params={"status": "bogus"}).status_code == 422


# ── get ─────────────────────────────────────────────────────────────────────

def test_get_inaccessible_is_404(client, db, make_user):
    other = make_user()
    other_repo = _seed_repo(db, other)
    hidden = Proposal(repository_id=other_repo.id, kind="dedup_merge",
                      status="pending", proposed_by=other.id)
    db.add(hidden)
    db.flush()
    resp = client.get(f"/api/v1/proposals/{hidden.id}")
    assert resp.status_code == 404


# ── decide (human-gated) ──────────────────────────────────────────────────────

def test_decide_human_accepts(client, repo, owner):
    # roadmap_order has no enactment handler → accept is a pure record (no side-effects).
    pid = client.post("/api/v1/proposals", json={
        "kind": "roadmap_order", "repository_id": str(repo.id),
    }).json()["id"]
    resp = client.post(f"/api/v1/proposals/{pid}/decide",
                       json={"decision": "accepted", "reason": "looks right"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "accepted"
    assert body["decided_by"] == str(owner.id)
    assert body["decision_reason"] == "looks right"


def test_decide_rejected(client, repo):
    pid = client.post("/api/v1/proposals", json={
        "kind": "roadmap_order", "repository_id": str(repo.id),
    }).json()["id"]
    resp = client.post(f"/api/v1/proposals/{pid}/decide",
                       json={"decision": "rejected", "reason": "wrong order"})
    assert resp.status_code == 200
    assert resp.json()["status"] == "rejected"


def test_decide_forbidden_for_agent(client, repo, agent_user):
    pid = client.post("/api/v1/proposals", json={
        "kind": "decomposition_plan", "repository_id": str(repo.id),
    }).json()["id"]
    client.set_user(agent_user)
    resp = client.post(f"/api/v1/proposals/{pid}/decide", json={"decision": "accepted"})
    assert resp.status_code == 403


def test_decide_already_decided_is_409(client, repo):
    pid = client.post("/api/v1/proposals", json={
        "kind": "roadmap_order", "repository_id": str(repo.id),
    }).json()["id"]
    assert client.post(f"/api/v1/proposals/{pid}/decide",
                       json={"decision": "accepted"}).status_code == 200
    resp = client.post(f"/api/v1/proposals/{pid}/decide", json={"decision": "rejected"})
    assert resp.status_code == 409


def test_decide_bad_decision_is_422(client, repo):
    pid = client.post("/api/v1/proposals", json={
        "kind": "roadmap_order", "repository_id": str(repo.id),
    }).json()["id"]
    resp = client.post(f"/api/v1/proposals/{pid}/decide", json={"decision": "maybe"})
    assert resp.status_code == 422


# ── on-accept enactment (decomposition_plan) ──────────────────────────────────

def test_accept_decomposition_plan_creates_and_links_issues(
    client, db, repo, make_issue, make_spec_doc, make_section
):
    from app.models.issue import Issue
    from app.models.issue_dependency import IssueDependency

    epic = make_issue()                       # the parent the stories hang under
    doc = make_spec_doc()
    sec = make_section(doc, title="Section A")

    payload = {
        "parent_issue_number": epic.number,
        "stories": [
            {"title": "Story one", "description": "do X", "spec_section_ids": [str(sec.id)]},
            {"title": "Story two"},
        ],
    }
    pid = client.post("/api/v1/proposals", json={
        "kind": "decomposition_plan", "repository_id": str(repo.id),
        "payload": payload, "rationale": "spec breakdown",
    }).json()["id"]

    resp = client.post(f"/api/v1/proposals/{pid}/decide", json={"decision": "accepted"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "accepted"
    enacted = body["payload"]["_enacted"]
    assert enacted["kind"] == "decomposition_plan"
    assert len(enacted["created_issues"]) == 2

    # both child issues exist in the repo
    titles = {i.title for i in db.query(Issue).filter(Issue.repository_id == repo.id).all()}
    assert {"Story one", "Story two"} <= titles

    # section A is now linked to the first created issue (coverage-gaps will see it as covered)
    db.refresh(sec)
    first_id = enacted["created_issues"][0]["issue_id"]
    assert str(sec.linked_issue_id) == first_id

    # the first child is parented under the epic
    import uuid as _uuid
    dep = (
        db.query(IssueDependency)
        .filter(IssueDependency.issue_id == _uuid.UUID(first_id), IssueDependency.type == "parent")
        .first()
    )
    assert dep is not None and dep.depends_on_issue_id == epic.id


def test_accept_decomposition_plan_no_stories_is_422_and_rolls_back(client, repo):
    pid = client.post("/api/v1/proposals", json={
        "kind": "decomposition_plan", "repository_id": str(repo.id),
        "payload": {"stories": []},
    }).json()["id"]
    resp = client.post(f"/api/v1/proposals/{pid}/decide", json={"decision": "accepted"})
    assert resp.status_code == 422
    # the accept was rolled back — proposal is still pending
    assert client.get(f"/api/v1/proposals/{pid}").json()["status"] == "pending"


def test_accept_decomposition_plan_bad_parent_is_422(client, repo):
    pid = client.post("/api/v1/proposals", json={
        "kind": "decomposition_plan", "repository_id": str(repo.id),
        "payload": {"parent_issue_number": 999999, "stories": [{"title": "X"}]},
    }).json()["id"]
    resp = client.post(f"/api/v1/proposals/{pid}/decide", json={"decision": "accepted"})
    assert resp.status_code == 422
