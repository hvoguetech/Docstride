"""Time in status (models/issue_status_period.py, services/issue_status.py): every status change ends one stay
and starts the next, whatever path made it, and the API totals the time per status.

DB-backed; skips when the dev Postgres is unreachable (conftest)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.models.issue_status_period import IssueStatusPeriod
from app.services import issue_status


@pytest.fixture()
def ws_repo(db, repo, support_ws):
    repo.workspace_id = support_ws.id
    db.flush()
    return repo


def _url(repo, issue):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/issues/{issue.number}/time-in-status"


def _stays(db, issue):
    return (db.query(IssueStatusPeriod).filter(IssueStatusPeriod.issue_id == issue.id)
            .order_by(IssueStatusPeriod.entered_at).all())


def test_a_change_closes_the_first_stay_and_opens_the_next(db, ws_repo, make_issue, owner):
    issue = make_issue()
    issue.created_at = datetime.now(timezone.utc) - timedelta(days=2)
    db.flush()
    assert issue_status.set_status(db, issue, "in_progress", actor=owner)
    stays = _stays(db, issue)
    assert [(s.status, s.left_at is None) for s in stays] == [("open", False), ("in_progress", True)]
    assert stays[1].source == "auto" and stays[1].set_by_id == owner.id
    assert (stays[0].left_at - stays[0].entered_at) >= timedelta(days=1, hours=23)


def test_paths_without_a_history_event_are_still_counted(db, ws_repo, make_issue, owner):
    issue = make_issue()
    issue_status.set_status(db, issue, "in_progress", actor=owner)
    # e.g. a run being requeued: no status_changed event is written
    issue_status.set_status(db, issue, "open", note="Requeued", record=False)
    assert [s.status for s in _stays(db, issue)] == ["open", "in_progress", "open"]
    assert sum(1 for s in _stays(db, issue) if s.left_at is None) == 1


def test_api_totals_time_per_status_in_first_entered_order(client, db, ws_repo, make_issue, owner):
    issue = make_issue()
    now = datetime.now(timezone.utc)
    for st, a, b in [("open", 10, 8), ("in_progress", 8, 5), ("blocked", 5, 4), ("in_progress", 4, 1)]:
        db.add(IssueStatusPeriod(issue_id=issue.id, status=st, entered_at=now - timedelta(days=a),
                                 left_at=now - timedelta(days=b)))
    db.add(IssueStatusPeriod(issue_id=issue.id, status="dev_done", entered_at=now - timedelta(days=1)))
    issue.status = "dev_done"
    db.flush()
    r = client.get(_url(ws_repo, issue))
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert [i["status"] for i in items] == ["open", "in_progress", "blocked", "dev_done"]
    days = {i["status"]: round(i["seconds"] / 86400) for i in items}
    assert days == {"open": 2, "in_progress": 6, "blocked": 1, "dev_done": 1}
    assert [i["current"] for i in items] == [False, False, False, True]


def test_an_issue_without_stays_reports_its_current_status(client, db, ws_repo, make_issue):
    issue = make_issue()
    r = client.get(_url(ws_repo, issue)).json()["items"]
    assert len(r) == 1 and r[0]["current"] is True

