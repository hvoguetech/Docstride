"""Claim gate (F13, front door) — agent.claim_issue.

An agent may only claim a spec-linked issue once EVERY linked spec is
agent_ready AND locked. Issues without a linked spec stay freely claimable.
"""


def _claim_url(repo, issue):
    owner = repo.owner.username
    return (
        f"/api/v1/repos/{owner}/{repo.name}/agent/claim-issue"
        f"?issue_number={issue.number}"
    )


def test_claim_blocked_when_spec_not_agent_ready(
    client, repo, agent_user, make_issue, make_spec_doc, link_issue_doc
):
    client.set_user(agent_user)
    issue = make_issue()
    doc = make_spec_doc(readiness="in_review", is_locked=True)  # not agent_ready
    link_issue_doc(issue, doc)

    resp = client.post(_claim_url(repo, issue), json={"agent_name": "claude"})

    assert resp.status_code == 423, resp.text
    assert "not agent_ready" in resp.json()["detail"]


def test_claim_blocked_when_spec_not_locked(
    client, repo, agent_user, make_issue, make_spec_doc, link_issue_doc
):
    client.set_user(agent_user)
    issue = make_issue()
    doc = make_spec_doc(readiness="agent_ready", is_locked=False)  # ready but unlocked
    link_issue_doc(issue, doc)

    resp = client.post(_claim_url(repo, issue), json={"agent_name": "claude"})

    assert resp.status_code == 423, resp.text
    assert "not locked" in resp.json()["detail"]


def test_claim_succeeds_when_agent_ready_and_locked(
    client, repo, agent_user, make_issue, make_spec_doc, link_issue_doc, db
):
    client.set_user(agent_user)
    issue = make_issue()
    doc = make_spec_doc(readiness="agent_ready", is_locked=True)
    link_issue_doc(issue, doc)

    resp = client.post(_claim_url(repo, issue), json={"agent_name": "claude"})

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "claimed"
    assert body["locked"] is True

    db.refresh(issue)
    db.refresh(doc)
    assert issue.is_locked is True
    assert issue.locked_by_id == agent_user.id
    # transition #5: agent_ready -> in_progress on claim
    assert doc.readiness == "in_progress"


def test_claim_unaffected_for_issue_without_spec(
    client, repo, agent_user, make_issue, db
):
    """No linked spec => not spec-gated => claim succeeds."""
    client.set_user(agent_user)
    issue = make_issue()

    resp = client.post(_claim_url(repo, issue), json={"agent_name": "claude"})

    assert resp.status_code == 200, resp.text
    db.refresh(issue)
    assert issue.locked_by_id == agent_user.id
