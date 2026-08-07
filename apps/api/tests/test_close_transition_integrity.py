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


def test_mark_dev_done_takes_effect_and_releases_lock(client, db, repo, make_issue, owner):
    issue = make_issue()
    issue.is_locked = True
    issue.locked_by_id = owner.id      # holder == caller, so the hand-off is allowed
    db.flush()

    url = f"/api/v1/repos/{repo.owner.username}/{repo.name}/agent/mark-dev-done"
    r = client.post(url, params={"issue_number": issue.number})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "dev_done" and body["locked"] is False

    db.refresh(issue)
    assert issue.status == "dev_done" and issue.is_locked is False and issue.locked_by_id is None


def test_update_ac_status_takes_effect(
    client, db, repo, make_issue, make_spec_doc, make_section, make_ac, link_issue_doc
):
    issue = make_issue()
    doc = make_spec_doc()
    link_issue_doc(issue, doc)
    section = make_section(doc)
    ac = make_ac(section)              # defaults not_met

    url = f"/api/v1/repos/{repo.owner.username}/{repo.name}/agent/update-ac-status"
    r = client.post(url, params={"bead_id": str(issue.number)}, json={
        "ac_id": str(ac.id), "status": "met", "evidence": "https://ci.example/run/1",
    })
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "met"

    db.refresh(ac)
    assert (ac.status.value if hasattr(ac.status, "value") else ac.status) == "met"
