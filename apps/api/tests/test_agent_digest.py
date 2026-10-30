"""Daily digest of agent activity (docs/agent-readiness-plan.md, M2.5)."""
from __future__ import annotations

import asyncio

from app.models.issue_event import IssueEvent
from app.services import agent_digest, notifications


def test_quiet_workspace_gets_no_digest(db, support_ws, repo):
    repo.workspace_id = support_ws.id
    db.flush()
    assert agent_digest.build(db, support_ws) is None


def test_digest_counts_agent_work_and_reaches_owner(db, support_ws, repo, make_issue, agent_user, monkeypatch):
    repo.workspace_id = support_ws.id
    db.flush()
    issue = make_issue()
    for t in ("priority_changed", "title_changed"):
        db.add(IssueEvent(issue_id=issue.id, repository_id=repo.id, event_type=t, actor_id=agent_user.id,
                          actor_name=agent_user.username, actor_type="agent"))
    db.add(IssueEvent(issue_id=issue.id, repository_id=repo.id, event_type="labeled", actor_type="human"))
    db.flush()
    d = agent_digest.build(db, support_ws)
    assert d["issue_changes"] == 2 and d["workspace"] == support_ws.slug
    assert "2 issue changes by agents" in agent_digest.render(d)

    sent = []
    async def _slack(url, text, channel=None):
        sent.append(text)
    monkeypatch.setattr(notifications, "send_slack_notification", _slack)
    support_ws.slack_webhook_url = "https://hooks.example/x"
    db.flush()
    assert asyncio.run(agent_digest.send_all(db)) >= 1
    assert sent and support_ws.slug in sent[0]
    assert any(n["type"] == "agent_digest" for n in notifications.get_notifications(db, support_ws.owner_id))
