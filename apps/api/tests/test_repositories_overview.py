"""GET /repos/overview — the Dashboard's issue counts in one call.

Per visible project: open, closed, and closed within the window; plus workspace totals with the
previous window for a "vs last period" comparison. Visibility follows GET /repos.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.models.issue import IssueState

URL = "/api/v1/repos/overview"


def _row(body, repo):
    return next(r for r in body["repos"] if r["id"] == str(repo.id))


def test_counts_open_closed_and_closed_in_window(client, db, repo, make_issue):
    now = datetime.now(timezone.utc)
    make_issue()
    make_issue()
    recent = make_issue(IssueState.CLOSED)
    recent.closed_at = now - timedelta(days=2)
    older = make_issue(IssueState.CLOSED)
    older.closed_at = now - timedelta(days=10)  # previous 7-day window
    ancient = make_issue(IssueState.CLOSED)
    ancient.closed_at = now - timedelta(days=40)
    db.flush()

    r = client.get(URL, params={"days": 7})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["window_days"] == 7
    row = _row(body, repo)
    assert (row["open"], row["closed"], row["closed_recent"]) == (2, 3, 1)
    assert len(row["closed_by_day"]) == 7 and sum(row["closed_by_day"]) == 1
    assert row["closed_by_day"][-3] == 1  # closed two days ago
    assert body["totals"]["closed_previous"] >= 1
    assert body["totals"]["open"] >= 2


def test_window_changes_the_recent_count(client, db, repo, make_issue):
    issue = make_issue(IssueState.CLOSED)
    issue.closed_at = datetime.now(timezone.utc) - timedelta(days=10)
    db.flush()
    assert _row(client.get(URL, params={"days": 7}).json(), repo)["closed_recent"] == 0
    assert _row(client.get(URL, params={"days": 30}).json(), repo)["closed_recent"] == 1


def test_project_with_no_issues_is_listed_with_zeros(client, repo):
    row = _row(client.get(URL).json(), repo)
    assert row["open"] == 0 and row["closed"] == 0 and row["closed_recent"] == 0


def test_other_users_projects_are_not_counted(client, make_user, repo, make_issue):
    make_issue()
    client.set_user(make_user())
    body = client.get(URL).json()
    assert all(r["id"] != str(repo.id) for r in body["repos"])


def test_days_is_bounded(client):
    assert client.get(URL, params={"days": 0}).status_code == 422
    assert client.get(URL, params={"days": 400}).status_code == 422


def test_closing_an_issue_records_closed_at_and_reopening_clears_it(client, db, owner, repo, make_issue):
    issue = make_issue()
    assert issue.closed_at is None
    url = f"/api/v1/repos/{owner.username}/{repo.name}/issues/{issue.number}"
    assert client.patch(url, json={"state": "closed"}).status_code == 200
    db.refresh(issue)
    assert issue.closed_at is not None
    assert _row(client.get(URL, params={"days": 7}).json(), repo)["closed_recent"] == 1
    assert client.patch(url, json={"state": "open"}).status_code == 200
    db.refresh(issue)
    assert issue.closed_at is None


def test_a_given_closed_at_is_kept(db, make_issue):
    from datetime import datetime, timedelta, timezone
    when = datetime.now(timezone.utc) - timedelta(days=20)
    issue = make_issue()
    issue.closed_at = when
    issue.state = IssueState.CLOSED
    db.flush()
    assert issue.closed_at == when


def test_next_release_overdue_and_people(client, db, owner, repo, make_issue):
    from datetime import datetime, timedelta, timezone
    from app.models.issue import Milestone
    from app.models.release import Release, ReleaseState
    now = datetime.now(timezone.utc)
    db.add(Release(repository_id=repo.id, name="v2.0", state=ReleaseState.PLANNED, target_date=now + timedelta(days=9)))
    db.add(Release(repository_id=repo.id, name="v1.9", state=ReleaseState.PLANNED, target_date=now + timedelta(days=4)))
    db.add(Release(repository_id=repo.id, name="v1.0", state=ReleaseState.RELEASED, target_date=now - timedelta(days=30)))
    db.add(Milestone(repository_id=repo.id, title="Beta", state=IssueState.OPEN, due_date=now - timedelta(days=2)))
    issue = make_issue()
    issue.assignees.append(owner)
    db.flush()

    row = _row(client.get(URL, params={"days": 7}).json(), repo)
    assert row["next_release"]["name"] == "v1.9"
    assert row["overdue"] == {"kind": "milestone", "name": "Beta", "days": 2}
    assert row["people"] == [owner.username]
    assert row["updated_recent"] >= 1


def test_quiet_project_has_no_release_or_people(client, repo):
    row = _row(client.get(URL).json(), repo)
    assert row["next_release"] is None and row["overdue"] is None and row["people"] == []
    assert row["closed_by_day"] == [0] * 7


def test_last_activity_follows_the_newest_issue(client, db, repo, make_issue):
    from datetime import datetime, timedelta, timezone
    repo.updated_at = datetime.now(timezone.utc) - timedelta(days=20)
    db.flush()
    before = _row(client.get(URL).json(), repo)["last_activity"]
    make_issue()
    db.flush()
    after = _row(client.get(URL).json(), repo)["last_activity"]
    assert after > before
