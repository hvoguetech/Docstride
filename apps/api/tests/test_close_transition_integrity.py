"""State-transition integrity for the close path (atlas #346).

The close endpoint (POST /repos/{owner}/{repo}/tasks/{id}/close, the close_work back door) must:
take effect or error, never report success while state is unchanged; release the claim lock on
close (the #145 "closed + still locked" residue); be idempotent; and 404 an unknown ref rather
than phantom-close. These exercise the HTTP path (the gate-service invariants live in
test_close_gate.py)."""

from app.models.issue import IssueState


def _close_url(repo, ident) -> str:
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/tasks/{ident}/close"


def test_close_takes_effect_releases_lock_and_returns_authoritative_state(
    client, db, repo, make_issue, make_user
):
    issue = make_issue()
    agent = make_user(user_type="agent")
    issue.is_locked = True            # simulate a claimed/locked issue (locked by someone else)
    issue.locked_by_id = agent.id
    db.flush()

    r = client.post(_close_url(repo, issue.number), params={"reason": "done"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "closed" and body["state"] == "closed"
    assert body["is_locked"] is False          # authoritative post-state, re-read server-side

    db.refresh(issue)
    assert issue.state == IssueState.CLOSED
    assert issue.is_locked is False and issue.locked_by_id is None   # lock released on close


def test_close_is_idempotent(client, repo, make_issue):
    issue = make_issue()
    url = _close_url(repo, issue.number)
    assert client.post(url).status_code == 200
    r2 = client.post(url)                        # re-close must not error or phantom-fail
    assert r2.status_code == 200
    assert r2.json()["state"] == "closed"


def test_close_unknown_ref_is_404_not_phantom(client, repo):
    # An unresolved ref must 404 — never return {status: closed} having mutated nothing (#145).
    r = client.post(_close_url(repo, 999999))
    assert r.status_code == 404
