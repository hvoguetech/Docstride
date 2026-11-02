"""Fleet view multi-tenant scoping (7i5.2, P0 security).

GET /fleet must only surface running agents attributable to repos the caller can access
(owns, or whose workspace they belong to) — never another tenant's running agents — and
the summary counts must be scoped the same way.

Real-Postgres savepoint harness (conftest.py).
"""

import uuid

from app.models.issue import Issue, IssueState
from app.models.repository import Repository, RepositoryVisibility
from app.services import run_lifecycle


def test_fleet_excludes_other_tenants_runs(client, db, repo, make_issue, make_user, agent_user):
    # My running agent on my repo's issue.
    mine = make_issue()
    mine.is_locked = True
    db.flush()
    my_run = run_lifecycle.open_run(
        db, session_id="fleet-mine", agent_user_id=agent_user.id, agent_name="me"
    )
    run_lifecycle.bind_bead(db, my_run, issue=mine)

    # A different tenant: their own repo + issue + running agent.
    owner2 = make_user()
    repo2 = Repository(
        owner_id=owner2.id,
        name=f"other_{uuid.uuid4().hex[:8]}",
        visibility=RepositoryVisibility.PRIVATE,
    )
    db.add(repo2)
    db.flush()
    foreign = Issue(
        repository_id=repo2.id,
        number=900001,
        title="foreign-secret",
        author_id=owner2.id,
        state=IssueState.OPEN,
    )
    foreign.is_locked = True
    db.add(foreign)
    db.flush()
    foreign_run = run_lifecycle.open_run(
        db, session_id="fleet-foreign", agent_user_id=owner2.id, agent_name="them"
    )
    run_lifecycle.bind_bead(db, foreign_run, issue=foreign)
    db.flush()

    resp = client.get("/api/v1/fleet")  # authenticated as the repo owner
    assert resp.status_code == 200, resp.text
    body = resp.json()

    titles = [r["issue_title"] for r in body["runs"]]
    assert mine.title in titles
    assert "foreign-secret" not in titles
    assert all(r["issue_number"] != 900001 for r in body["runs"])

    # Summary counts are scoped to the caller's repos too.
    assert body["summary"]["active_runs"] == 1
    assert body["summary"]["in_progress"] == 1  # only my locked issue, not the foreign one


def test_fleet_empty_for_user_with_no_repos(client, db, make_user):
    """A user who can't access any repo sees an empty fleet (not a global dump)."""
    stranger = make_user()
    client.set_user(stranger)
    resp = client.get("/api/v1/fleet")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["runs"] == []
    assert body["summary"] == {"active_runs": 0, "in_progress": 0, "blocked": 0, "stuck": 0,
                               "unlinked_runs": 0, "waiting": 0}
