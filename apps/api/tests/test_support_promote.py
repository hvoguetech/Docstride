"""Promote a support ticket into a gpm Issue(type='ticket') — the hybrid link."""

import pytest

from app.models.issue import Issue
from app.models.support import SupportTicket
from app.schemas.support import IssueEvent
from app.services import support_intake


@pytest.fixture()
def ticket(db):
    res = support_intake.ingest_event(db, IssueEvent(
        channel="slack", source_message_id="promo-1", reporter_external_id="U9",
        reporter_display="cx-user", body="the billing page is broken",
    ))
    return db.query(SupportTicket).filter(SupportTicket.id == res.ticket_id).first()


def test_promote_creates_linked_issue(client, db, repo, owner, ticket):
    resp = client.post(f"/api/v1/support/tickets/{ticket.id}/promote",
                       json={"owner": owner.username, "repo": repo.name})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["already_promoted"] is False

    issue = db.query(Issue).filter(Issue.id == body["issue_id"]).first()
    assert issue is not None
    assert issue.type == "ticket"
    assert issue.repository_id == repo.id
    assert "billing page is broken" in issue.body
    # the ticket now links to the issue
    db.refresh(ticket)
    assert str(ticket.promoted_issue_id) == str(issue.id)


def test_promote_is_idempotent(client, db, repo, owner, ticket):
    first = client.post(f"/api/v1/support/tickets/{ticket.id}/promote",
                        json={"owner": owner.username, "repo": repo.name}).json()
    second = client.post(f"/api/v1/support/tickets/{ticket.id}/promote",
                         json={"owner": owner.username, "repo": repo.name}).json()
    assert second["already_promoted"] is True
    assert second["issue_id"] == first["issue_id"]
    # only one ticket-typed issue created
    assert db.query(Issue).filter(Issue.repository_id == repo.id, Issue.type == "ticket").count() == 1


def test_promote_unknown_repo_404(client, db, ticket):
    resp = client.post(f"/api/v1/support/tickets/{ticket.id}/promote",
                       json={"owner": "nobody", "repo": "nope"})
    assert resp.status_code == 404
