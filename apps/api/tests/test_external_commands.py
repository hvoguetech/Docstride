"""External-pipeline commands + crew pull-loop transport (docs/external-pipelines-plan.md).

register (mint scoped agent → command) → invoke (enqueue) → pull → claim → submit outcome (→ a
governed proposal pending human ratification). The HTTP `client` fixture stubs auth, so we drive the
crew side by ``set_user`` to the minted agent-user (the real transport uses its scoped gpc_ key).
"""

from app.models.user import User
from app.models.proposal import Proposal
from app.models.command import CommandInvocation


def _mint(client, slug, key="spec_writer"):
    r = client.post(f"/api/v1/workspaces/{slug}/agents/{key}/mint-key", json={})
    assert r.status_code == 201, r.text
    return r.json()["username"]


def _commands(slug):
    return f"/api/v1/workspaces/{slug}/commands"


def test_full_pull_loop(client, support_ws, db):
    agent_username = _mint(client, support_ws.slug)

    # register (owner)
    c = client.post(_commands(support_ws.slug), json={
        "slug": "decompose", "title": "Decompose spec", "agent_username": agent_username})
    assert c.status_code == 201, c.text
    assert c.json()["agent_username"] == agent_username

    # invoke (owner) → pending invocation
    inv = client.post(f"{_commands(support_ws.slug)}/decompose/invoke", json={"payload": {"spec_id": "x"}})
    assert inv.status_code == 201, inv.text
    token = inv.json()["correlation_token"]

    # switch to the crew (the minted agent) and pull its work
    agent = db.query(User).filter(User.username == agent_username).first()
    client.set_user(agent)
    work = client.get("/api/v1/agent/work").json()
    assert [w for w in work if w["correlation_token"] == token], work
    inv_id = next(w["id"] for w in work if w["correlation_token"] == token)

    # claim
    claimed = client.post(f"/api/v1/agent/work/{inv_id}/claim")
    assert claimed.status_code == 200 and claimed.json()["status"] == "claimed"

    # return the outcome → a governed proposal pending ratification
    out = client.post("/api/v1/agent/outcomes", json={
        "correlation_token": token, "kind": "decomposition_plan",
        "payload": {"stories": [{"title": "A"}]}, "rationale": "crew result"})
    assert out.status_code == 201, out.text
    pid = out.json()["proposal_id"]
    assert out.json()["status"] == "pending"

    prop = db.query(Proposal).filter(Proposal.id == pid).first()
    assert prop is not None and str(prop.workspace_id) == str(support_ws.id)
    assert prop.kind == "decomposition_plan" and prop.status == "pending" and prop.proposed_by == agent.id

    ci = db.query(CommandInvocation).filter(CommandInvocation.id == inv_id).first()
    assert ci.status == "done" and str(ci.proposal_id) == pid


def test_register_requires_owner(client, support_ws, make_user):
    agent_username = _mint(client, support_ws.slug)
    client.set_user(make_user(user_type="human"))
    r = client.post(_commands(support_ws.slug), json={
        "slug": "x", "title": "X", "agent_username": agent_username})
    assert r.status_code == 403


def test_register_unknown_agent_404(client, support_ws):
    r = client.post(_commands(support_ws.slug), json={
        "slug": "x", "title": "X", "agent_username": "nope-agent"})
    assert r.status_code == 404


def test_invoke_unknown_command_404(client, support_ws):
    assert client.post(f"{_commands(support_ws.slug)}/nope/invoke", json={}).status_code == 404


def test_pull_requires_scoped_agent(client, support_ws):
    # A human (the owner) is not a scoped agent → the crew transport rejects them.
    assert client.get("/api/v1/agent/work").status_code == 403


def test_outcome_bad_kind_422(client, support_ws, db):
    agent_username = _mint(client, support_ws.slug)
    client.post(_commands(support_ws.slug), json={
        "slug": "d2", "title": "D2", "agent_username": agent_username})
    token = client.post(f"{_commands(support_ws.slug)}/d2/invoke", json={}).json()["correlation_token"]
    agent = db.query(User).filter(User.username == agent_username).first()
    client.set_user(agent)
    r = client.post("/api/v1/agent/outcomes", json={"correlation_token": token, "kind": "not_a_kind"})
    assert r.status_code == 422


def test_outcome_foreign_invocation_404(client, support_ws, db):
    # An agent can't submit an outcome for another agent's invocation.
    a1 = _mint(client, support_ws.slug)
    a2 = _mint(client, support_ws.slug)
    client.post(_commands(support_ws.slug), json={"slug": "d3", "title": "D3", "agent_username": a1})
    token = client.post(f"{_commands(support_ws.slug)}/d3/invoke", json={}).json()["correlation_token"]
    other = db.query(User).filter(User.username == a2).first()
    client.set_user(other)
    r = client.post("/api/v1/agent/outcomes", json={
        "correlation_token": token, "kind": "decomposition_plan"})
    assert r.status_code == 404
