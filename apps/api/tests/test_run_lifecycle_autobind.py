"""autobind repo attribution — a run is stamped with repository_id from owner/repo
even without a claimed issue.

Regression: AgentRun.repository_id was never set on ingest, so repo-scoped reads
(direction_reuse / get_prior_directions) matched nothing in production. The telemetry
hook forwards the ros MCP headers (X-GPM-Owner/X-GPM-Repo) as owner/repo; autobind now
resolves them to the repository and denormalizes repository_id onto the run.
"""

from app.models.agent_trace import AgentRun
from app.services import run_lifecycle


def _run(db):
    run = AgentRun(agent_name="claude-code", status="running")
    db.add(run)
    db.flush()
    return run


def test_autobind_stamps_repository_without_an_issue(db, repo, owner):
    run = _run(db)
    assert run.repository_id is None
    run_lifecycle.autobind(db, run, owner=owner.username, repo=repo.name)  # no issue_number
    assert run.repository_id == repo.id


def test_autobind_unknown_repo_leaves_run_unbound(db, repo, owner):
    run = _run(db)
    run_lifecycle.autobind(db, run, owner=owner.username, repo="no-such-repo")
    assert run.repository_id is None


def test_autobind_without_owner_repo_is_noop(db):
    run = _run(db)
    run_lifecycle.autobind(db, run)  # nothing to resolve
    assert run.repository_id is None
