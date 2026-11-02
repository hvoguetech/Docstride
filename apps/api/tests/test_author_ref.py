"""Issues and comments carry their author (name + person/agent), so the issue page never shows
"unknown"."""


def test_issue_and_comment_carry_author(client, repo, owner, make_issue, agent_user):
    issue = make_issue()
    base = f"/api/v1/repos/{repo.owner.username}/{repo.name}/issues/{issue.number}"
    a = client.get(base).json()["author"]
    assert a["username"] == owner.username and a["user_type"] == "human"
    client.set_user(agent_user)
    issue.is_locked, issue.locked_by_id = True, agent_user.id
    client.post(f"{base}/comments", json={"body": "done with the migration"})
    comments = client.get(f"{base}/comments").json()
    mine = next(c for c in comments if c["body"] == "done with the migration")
    assert mine["author"]["username"] == agent_user.username and mine["author"]["user_type"] == "agent"
