"""Dev Done handoff (agent.mark_dev_done).

'dev_done' is a board STATUS, not a close: state stays OPEN, no AC-at-close gate
fires, and the claim-lock is released so the work leaves the agent's active set and
lands in the human review queue. Because mark_dev_done unlocks the issue, the ready
queue must explicitly exclude dev_done (else it would re-enter the agent pool).
"""

from app.models.issue import IssueState


def _url(repo, issue):
    owner = repo.owner.username
    return (
        f"/api/v1/repos/{owner}/{repo.name}/agent/mark-dev-done"
        f"?issue_number={issue.number}"
    )


def test_mark_dev_done_sets_status_unlocks_and_keeps_state_open(
    client, db, repo, agent_user, make_issue
):
    client.set_user(agent_user)
    issue = make_issue()
    # Simulate an in-flight claim by this agent.
    issue.status = "in_progress"
    issue.is_locked = True
    issue.locked_by_id = agent_user.id
    db.flush()

    resp = client.post(_url(repo, issue))

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "dev_done"
    assert body["locked"] is False
    assert body["state"] == "open"  # NOT a close

    db.refresh(issue)
    assert issue.status == "dev_done"
    assert issue.state == IssueState.OPEN          # state untouched — no close
    assert issue.is_locked is False                # claim released
    assert issue.locked_by_id is None


def test_mark_dev_done_records_status_changed_event(
    client, db, repo, agent_user, make_issue
):
    from app.models.issue_event import IssueEvent

    client.set_user(agent_user)
    issue = make_issue()
    issue.status = "in_progress"
    db.flush()

    resp = client.post(_url(repo, issue))
    assert resp.status_code == 200, resp.text

    ev = (
        db.query(IssueEvent)
        .filter(IssueEvent.issue_id == issue.id, IssueEvent.event_type == "status_changed")
        .order_by(IssueEvent.created_at.desc())
        .first()
    )
    assert ev is not None
    assert ev.payload["new_value"] == "dev_done"
    assert ev.payload["old_value"] == "in_progress"


def test_mark_dev_done_blocked_when_locked_by_another(
    client, db, repo, agent_user, make_issue, make_user
):
    other = make_user()
    issue = make_issue()
    issue.is_locked = True
    issue.locked_by_id = other.id
    db.flush()

    client.set_user(agent_user)
    resp = client.post(_url(repo, issue))

    assert resp.status_code == 423, resp.text
    db.refresh(issue)
    assert issue.status != "dev_done"  # untouched


def test_dev_done_issue_excluded_from_ready_queue(
    client, db, repo, agent_user, make_issue
):
    """mark_dev_done releases the lock, so without the queue filter the item would
    re-enter the agent pool. It must NOT appear in the ready queue."""
    client.set_user(agent_user)
    handed_off = make_issue()
    still_open = make_issue()
    db.flush()

    resp = client.post(_url(repo, handed_off))
    assert resp.status_code == 200, resp.text

    queue_url = f"/api/v1/repos/{repo.owner.username}/{repo.name}/beads/queue"
    nums = [t["issue_number"] for t in client.get(queue_url).json()["tasks"]]
    assert still_open.number in nums
    assert handed_off.number not in nums


def test_mark_dev_done_missing_issue_404(client, repo, agent_user):
    client.set_user(agent_user)
    owner = repo.owner.username
    resp = client.post(
        f"/api/v1/repos/{owner}/{repo.name}/agent/mark-dev-done?issue_number=999999"
    )
    assert resp.status_code == 404
