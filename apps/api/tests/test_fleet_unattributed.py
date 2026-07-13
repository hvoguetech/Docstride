"""Fleet attribution beyond claimed issues (atlas #219).

A running agent should show even before it claims an issue — attributed via the run's own
denormalized ``repository_id`` — and a run with no attribution at all should surface to its
owner in an ``unattributed`` bucket, never to other tenants.
"""

import uuid

from app.models.repository import Repository, RepositoryVisibility
from app.services import run_lifecycle


def _running_run(db, *, user_id, session, repository_id=None, issue=None):
    run = run_lifecycle.open_run(db, session_id=session, agent_user_id=user_id, agent_name="a")
    if issue is not None:
        run_lifecycle.bind_bead(db, run, issue=issue)
    if repository_id is not None:
        run.repository_id = repository_id
    db.flush()
    return run


def test_issueless_run_shows_via_repository_id(client, db, repo, owner):
    # Bound to my repo but with NO claimed issue — used to be dropped.
    run = _running_run(db, user_id=owner.id, session="repo-only", repository_id=repo.id)
    body = client.get("/api/v1/fleet").json()

    row = next((r for r in body["runs"] if r["run_id"] == str(run.id)), None)
    assert row is not None, "issue-less repo-bound run should appear in the fleet"
    assert row["issue_number"] is None
    assert row["repo"]  # repo slug populated from run.repository_id
    assert body["unattributed"] == []  # attributed → not an orphan


def test_unattributed_run_shows_to_owner(client, db, owner):
    run = _running_run(db, user_id=owner.id, session="orphan")
    body = client.get("/api/v1/fleet").json()

    assert [u["run_id"] for u in body["unattributed"]] == [str(run.id)]
    assert body["summary"]["unlinked_runs"] == 1
    assert all(r["run_id"] != str(run.id) for r in body["runs"])  # not a normal row


def test_other_users_unattributed_run_hidden(client, db, owner, make_user):
    other = make_user()
    run = _running_run(db, user_id=other.id, session="orphan-other")
    body = client.get("/api/v1/fleet").json()  # caller = owner

    assert body["unattributed"] == []
    assert body["summary"]["unlinked_runs"] == 0
    assert all(r["run_id"] != str(run.id) for r in body["runs"])


def test_run_in_inaccessible_repo_omitted(client, db, owner, repo, make_user):
    # Another tenant's repo; a run bound to it via repository_id only. owner has `repo`, so
    # repo_ids is non-empty and the loop's tenant check (repo not in repo_ids) is exercised.
    other = make_user()
    repo2 = Repository(owner_id=other.id, name=f"x_{uuid.uuid4().hex[:8]}",
                       visibility=RepositoryVisibility.PRIVATE)
    db.add(repo2)
    db.flush()
    run = _running_run(db, user_id=other.id, session="foreign-repo", repository_id=repo2.id)

    body = client.get("/api/v1/fleet").json()  # caller = owner, no access to repo2
    assert all(r["run_id"] != str(run.id) for r in body["runs"])  # not leaked
    assert body["unattributed"] == []  # has repository_id → not an orphan, and not caller's
