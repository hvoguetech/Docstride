"""GET /activity/feed labels each item with its project ({owner, name}), so the Dashboard can show
"demo-project · 2h" and link to it."""
from __future__ import annotations

from app.models.issue_event import IssueEvent


def test_governance_items_carry_their_repository(client, db, owner, repo, make_issue):
    issue = make_issue()
    db.add(IssueEvent(issue_id=issue.id, repository_id=repo.id, event_type="closed",
                      actor_id=owner.id, actor_name=owner.username, payload={}))
    db.flush()
    r = client.get("/api/v1/activity/feed", params={"days": 7, "source": "governance"})
    assert r.status_code == 200, r.text
    mine = [i for i in r.json()["items"] if i["issue_number"] == issue.number]
    assert mine, r.json()
    assert mine[0]["repository"] == {"owner": owner.username, "name": repo.name}
