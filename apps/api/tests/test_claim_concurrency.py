"""Claim serialization (atlas #347 — concurrency + idempotency, AC #3).

The claim endpoint row-locks the issue (SELECT ... FOR UPDATE) so two concurrent claims serialize:
exactly one wins, the other gets a clear conflict. A true two-connection race isn't expressible in
the single-connection test sandbox, so this asserts the conflict *response* (the necessary
condition); the row lock is what provides the concurrency guarantee at the DB layer.
"""


def _claim_url(repo) -> str:
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/agent/claim-issue"


def test_second_claimant_is_rejected_and_first_holds(client, db, repo, make_issue, make_user):
    issue = make_issue()                       # no linked spec → freely claimable
    a = make_user(user_type="agent")
    b = make_user(user_type="agent")
    url = _claim_url(repo)

    client.set_user(a)
    r1 = client.post(url, params={"issue_number": issue.number}, json={"agent_name": "A"})
    assert r1.status_code == 200, r1.text

    client.set_user(b)
    r2 = client.post(url, params={"issue_number": issue.number}, json={"agent_name": "B"})
    assert r2.status_code == 423                # clear conflict — B loses

    db.refresh(issue)
    assert issue.is_locked is True and issue.locked_by_id == a.id


def test_reclaim_by_holder_is_idempotent(client, db, repo, make_issue, make_user):
    issue = make_issue()
    a = make_user(user_type="agent")
    url = _claim_url(repo)

    client.set_user(a)
    assert client.post(url, params={"issue_number": issue.number}, json={"agent_name": "A"}).status_code == 200
    # Re-claim by the same holder must succeed (not self-conflict).
    r2 = client.post(url, params={"issue_number": issue.number}, json={"agent_name": "A"})
    assert r2.status_code == 200, r2.text
    db.refresh(issue)
    assert issue.locked_by_id == a.id
