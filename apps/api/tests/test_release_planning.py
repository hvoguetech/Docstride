"""Release-centric agentic planning (7i5.1): the release is the gated planning spine.

  - ship is blocked while the release has open issues (409 + the open list); closing
    already enforces AC-met-with-evidence, so all-closed transitively = all-AC-met,
  - force=true overrides the gate,
  - an empty release ships,
  - GET /beads/queue?release_id= scopes the agent ready-queue to one release.

Real-Postgres savepoint harness (conftest.py).
"""

from app.models.issue import IssueState
from app.models.release import Release, ReleaseState


def _make_release(db, repo, name="v1.0", state=ReleaseState.IN_PROGRESS) -> Release:
    rel = Release(repository_id=repo.id, name=name, state=state)
    db.add(rel)
    db.flush()
    return rel


def _ship_url(repo, rel):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/releases/{rel.id}/ship"


def _queue_url(repo, release_id=None):
    base = f"/api/v1/repos/{repo.owner.username}/{repo.name}/beads/queue"
    return f"{base}?release_id={release_id}" if release_id else base


def test_ship_blocked_when_release_has_open_issues(client, db, repo, make_issue):
    rel = _make_release(db, repo)
    iss = make_issue()  # open
    iss.release_id = rel.id
    db.flush()

    resp = client.post(_ship_url(repo, rel), json={})
    assert resp.status_code == 409, resp.text
    detail = resp.json()["detail"]
    assert detail["reason"] == "release_not_ready"
    assert any(o["number"] == iss.number for o in detail["open_issues"])
    db.refresh(rel)
    assert rel.state == ReleaseState.IN_PROGRESS  # not shipped


def test_ship_succeeds_when_all_issues_closed(client, db, repo, make_issue):
    rel = _make_release(db, repo)
    iss = make_issue(state=IssueState.CLOSED)
    iss.release_id = rel.id
    db.flush()

    resp = client.post(_ship_url(repo, rel), json={})
    assert resp.status_code == 200, resp.text
    db.refresh(rel)
    assert rel.state == ReleaseState.RELEASED


def test_ship_force_overrides_open_issues(client, db, repo, make_issue):
    rel = _make_release(db, repo)
    iss = make_issue()  # open
    iss.release_id = rel.id
    db.flush()

    resp = client.post(_ship_url(repo, rel), json={"force": True})
    assert resp.status_code == 200, resp.text
    db.refresh(rel)
    assert rel.state == ReleaseState.RELEASED


def test_ship_empty_release_succeeds(client, db, repo):
    rel = _make_release(db, repo)
    db.flush()
    resp = client.post(_ship_url(repo, rel), json={})
    assert resp.status_code == 200, resp.text


def test_ready_queue_scoped_to_release(client, db, repo, make_issue):
    rel = _make_release(db, repo)
    in_rel = make_issue()
    in_rel.release_id = rel.id
    out_rel = make_issue()  # not in any release
    db.flush()

    all_nums = [t["issue_number"] for t in client.get(_queue_url(repo)).json()["tasks"]]
    assert in_rel.number in all_nums and out_rel.number in all_nums

    scoped = client.get(_queue_url(repo, rel.id)).json()["tasks"]
    assert [t["issue_number"] for t in scoped] == [in_rel.number]
