"""Session-start cross-session context in get_agent_context (atlas #196).

get_agent_context now surfaces two best-effort, informational blocks so a fresh session
doesn't lose context: `prior_directions` (recurring human steers, from #178) and
`recent_findings` (recent workspace-SHARED notes). They are separate from the ranked
context_window; personal notes are never surfaced.
"""

from app.models.agent_trace import AgentRun, AgentTraceEvent
from app.models.note import Note


def _ctx_url(owner, repo, number):
    return f"/api/v1/repos/{owner.username}/{repo.name}/agent/context?issue_number={number}"


def _seed_direction(db, repo, text, subtype="steer", runs=1):
    """Seed ``text`` as a direction across ``runs`` SEPARATE runs (distinct sessions)."""
    for _ in range(runs):
        run = AgentRun(repository_id=repo.id, status="completed", agent_name="claude-code")
        db.add(run)
        db.flush()
        db.add(AgentTraceEvent(run_id=run.id, seq=1, type="message", role="user",
                               message_subtype=subtype, preview=text))
        db.flush()


def test_prior_directions_surfaced_only_when_recurring(client, owner, repo, make_issue, db):
    """Demoted (atlas #451): auto-inject only directions that recurred across ≥2 runs.

    A one-off direction is NOT injected (it's available on demand / in the Directions tab);
    a direction repeated across separate sessions IS."""
    issue = make_issue()
    _seed_direction(db, repo, "commit the migration first", runs=1)          # one-off → excluded
    _seed_direction(db, repo, "run the tests before handing off", runs=2)     # recurring → included

    r = client.get(_ctx_url(owner, repo, issue.number))
    assert r.status_code == 200, r.text
    texts = [d["text"] for d in r.json()["prior_directions"]]
    assert any("run the tests before handing off" in t for t in texts)
    assert not any("commit the migration first" in t for t in texts)


def test_recent_findings_shared_only(client, owner, repo, make_issue, db):
    issue = make_issue()
    db.add_all([
        Note(repository_id=repo.id, workspace_id=repo.workspace_id, author_id=owner.id,
             title="shared finding", body="refactor the auth module", is_shared=True),
        Note(repository_id=repo.id, workspace_id=repo.workspace_id, author_id=owner.id,
             title="personal note", body="my private todo", is_shared=False),
    ])
    db.flush()
    r = client.get(_ctx_url(owner, repo, issue.number))
    assert r.status_code == 200, r.text
    titles = [f["title"] for f in r.json()["recent_findings"]]
    assert "shared finding" in titles
    assert "personal note" not in titles  # personal notes never leak into agent context


def test_blocks_present_and_empty_by_default(client, owner, repo, make_issue):
    issue = make_issue()
    r = client.get(_ctx_url(owner, repo, issue.number))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["prior_directions"] == []
    assert body["recent_findings"] == []
    assert "session_context" in body["agent_instructions"]


def test_context_survives_directions_failure(client, owner, repo, make_issue, monkeypatch):
    issue = make_issue()
    from app.services import direction_reuse

    def _boom(*a, **k):
        raise RuntimeError("boom")

    monkeypatch.setattr(direction_reuse, "recurring_directions", _boom)
    r = client.get(_ctx_url(owner, repo, issue.number))
    assert r.status_code == 200, r.text  # best-effort: failure swallowed
    assert r.json()["prior_directions"] == []
