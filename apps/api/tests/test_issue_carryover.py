"""Session carryover — save + surface in get_issue_context (atlas #198).

An agent saves a per-issue handoff (summary + next_steps); the latest carryovers for that
issue appear in get_agent_context so the next session picks up where the last left off.
Issue-scoped, bounded, best-effort.
"""


def _carryover_url(owner, repo, number):
    return f"/api/v1/repos/{owner.username}/{repo.name}/issues/{number}/carryover"


def _ctx_url(owner, repo, number):
    return f"/api/v1/repos/{owner.username}/{repo.name}/agent/context?issue_number={number}"


def test_save_and_surface_in_context(client, owner, repo, make_issue):
    issue = make_issue()
    r = client.post(_carryover_url(owner, repo, issue.number),
                    json={"summary": "wired the endpoint; tests green", "next_steps": "add the web panel"})
    assert r.status_code == 201, r.text

    ctx = client.get(_ctx_url(owner, repo, issue.number))
    assert ctx.status_code == 200, ctx.text
    co = ctx.json()["carryover"]
    assert len(co) == 1
    assert co[0]["summary"].startswith("wired the endpoint")
    assert co[0]["next_steps"] == "add the web panel"
    assert "carryover" in ctx.json()["agent_instructions"]


def test_carryover_is_issue_scoped(client, owner, repo, make_issue):
    a = make_issue()
    b = make_issue()
    client.post(_carryover_url(owner, repo, a.number), json={"summary": "for issue A"})
    ctx_b = client.get(_ctx_url(owner, repo, b.number))
    assert ctx_b.status_code == 200
    assert ctx_b.json()["carryover"] == []  # A's handoff never shows on B


def test_latest_first_and_bounded(client, owner, repo, make_issue, db):
    # Seed with EXPLICIT distinct created_at: the API path uses now() = transaction time,
    # which ties within the test's single transaction (in prod each save is its own request).
    from datetime import datetime, timedelta, timezone
    from app.models.issue_carryover import IssueCarryover
    issue = make_issue()
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    for i in range(4):
        db.add(IssueCarryover(issue_id=issue.id, repository_id=repo.id,
                              summary=f"handoff {i}", created_at=base + timedelta(minutes=i)))
    db.flush()
    ctx = client.get(_ctx_url(owner, repo, issue.number))
    co = ctx.json()["carryover"]
    assert len(co) == 3                       # bounded to the latest 3
    assert co[0]["summary"] == "handoff 3"    # newest first
    assert co[2]["summary"] == "handoff 1"    # oldest of the 3; "handoff 0" dropped


def test_empty_by_default(client, owner, repo, make_issue):
    issue = make_issue()
    ctx = client.get(_ctx_url(owner, repo, issue.number))
    assert ctx.json()["carryover"] == []


def test_list_endpoint_newest_first(client, owner, repo, make_issue, db):
    from datetime import datetime, timedelta, timezone
    from app.models.issue_carryover import IssueCarryover
    issue = make_issue()
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    db.add(IssueCarryover(issue_id=issue.id, repository_id=repo.id, summary="first", created_at=base))
    db.add(IssueCarryover(issue_id=issue.id, repository_id=repo.id, summary="second",
                          created_at=base + timedelta(minutes=1)))
    db.flush()
    r = client.get(_carryover_url(owner, repo, issue.number))
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert items[0]["summary"] == "second" and items[1]["summary"] == "first"


def test_save_requires_summary(client, owner, repo, make_issue):
    issue = make_issue()
    r = client.post(_carryover_url(owner, repo, issue.number), json={"next_steps": "x"})
    assert r.status_code == 422, r.text  # summary required
