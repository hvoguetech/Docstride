"""Promote a support ticket into a gpm Issue(type='ticket') — workspace-scoped."""

import pytest

from app.models.issue import Issue
from app.models.support import SupportCustomer, SupportTicket


@pytest.fixture()
def ticket(db, support_ws):
    cust = SupportCustomer(name="Acme", workspace_id=support_ws.id)
    db.add(cust)
    db.flush()
    t = SupportTicket(customer_id=cust.id, channel="slack", source_message_id="promo-1",
                      reporter_external_id="U9", reporter_display="cx-user",
                      body_normalized="the billing page is broken", status="open")
    db.add(t)
    db.flush()
    return t


def _promote(support_ws, ticket_id):
    return f"/api/v1/workspaces/{support_ws.slug}/support/tickets/{ticket_id}/promote"


def test_promote_creates_linked_issue(client, db, support_ws, repo, owner, ticket):
    resp = client.post(_promote(support_ws, ticket.id),
                       json={"owner": owner.username, "repo": repo.name})
    assert resp.status_code == 200, resp.text
    assert resp.json()["already_promoted"] is False
    issue = db.query(Issue).filter(Issue.id == resp.json()["issue_id"]).first()
    assert issue is not None and issue.type == "ticket" and issue.repository_id == repo.id
    assert "billing page is broken" in issue.body
    db.refresh(ticket)
    assert str(ticket.promoted_issue_id) == str(issue.id)


def test_promote_is_idempotent(client, db, support_ws, repo, owner, ticket):
    first = client.post(_promote(support_ws, ticket.id),
                        json={"owner": owner.username, "repo": repo.name}).json()
    second = client.post(_promote(support_ws, ticket.id),
                         json={"owner": owner.username, "repo": repo.name}).json()
    assert second["already_promoted"] is True
    assert second["issue_id"] == first["issue_id"]
    assert db.query(Issue).filter(Issue.repository_id == repo.id, Issue.type == "ticket").count() == 1


def test_promote_unknown_repo_404(client, db, support_ws, ticket):
    resp = client.post(_promote(support_ws, ticket.id),
                       json={"owner": "nobody", "repo": "nope"})
    assert resp.status_code == 404
