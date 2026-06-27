"""Workspace-scoped two-audience access — clients see only their account's tickets;
staff (workspace members) see all and own staff-only actions. Routes live under
/workspaces/{slug}/support."""

import pytest

from app.models.support import SupportCustomer, SupportTicket, SupportCustomerMember


@pytest.fixture()
def two_customers(db, support_ws):
    a = SupportCustomer(name="Acme", workspace_id=support_ws.id)
    b = SupportCustomer(name="Beta", workspace_id=support_ws.id)
    db.add_all([a, b])
    db.flush()
    db.add(SupportTicket(customer_id=a.id, channel="slack", source_message_id="a-1",
                         body_normalized="acme issue", status="open"))
    db.add(SupportTicket(customer_id=b.id, channel="slack", source_message_id="b-1",
                         body_normalized="beta issue", status="open"))
    db.flush()
    return a, b


def _make_client_user(db, make_user, customer):
    u = make_user(user_type="human")
    db.add(SupportCustomerMember(customer_id=customer.id, user_id=u.id))
    db.flush()
    return u


def _base(ws):
    return f"/api/v1/workspaces/{ws.slug}/support"


def test_staff_sees_all_tickets(client, db, support_ws, two_customers):
    # default client-fixture user (owner) OWNS support_ws → staff
    resp = client.get(f"{_base(support_ws)}/tickets")
    assert resp.status_code == 200, resp.text
    bodies = {t["body_normalized"] for t in resp.json()}
    assert bodies == {"acme issue", "beta issue"}


def test_client_sees_only_their_account(client, db, support_ws, two_customers, make_user):
    a, b = two_customers
    client.set_user(_make_client_user(db, make_user, a))
    resp = client.get(f"{_base(support_ws)}/tickets")
    assert resp.status_code == 200
    assert {t["body_normalized"] for t in resp.json()} == {"acme issue"}


def test_client_blocked_from_staff_actions(client, db, support_ws, two_customers, make_user):
    a, _ = two_customers
    client.set_user(_make_client_user(db, make_user, a))
    assert client.post(f"{_base(support_ws)}/customers", json={"name": "X"}).status_code == 403
    assert client.put(f"{_base(support_ws)}/customers/{a.id}/connectors",
                      json={"channel": "slack", "enabled": True}).status_code == 403
    t = db.query(SupportTicket).filter(SupportTicket.customer_id == a.id).first()
    assert client.post(f"{_base(support_ws)}/tickets/{t.id}/promote",
                       json={"owner": "x", "repo": "y"}).status_code == 403


def test_staff_link_then_user_scoped(client, db, support_ws, two_customers, make_user):
    a, _ = two_customers
    u = make_user(user_type="human", username="client_jane")
    resp = client.post(f"{_base(support_ws)}/customers/{a.id}/members", json={"user": "client_jane"})
    assert resp.status_code == 201, resp.text
    client.set_user(u)
    assert {t["body_normalized"] for t in client.get(f"{_base(support_ws)}/tickets").json()} == {"acme issue"}


def test_add_member_provisions_oauth_ready_user(client, db, support_ws, two_customers):
    from app.models.user import User
    a, _ = two_customers
    resp = client.post(f"{_base(support_ws)}/customers/{a.id}/members",
                       json={"user": "newclient@acme.com"})
    assert resp.status_code == 201, resp.text
    assert resp.json()["created_user"] is True
    u = db.query(User).filter(User.email == "newclient@acme.com").first()
    assert u is not None and len(u.username) <= 20 and u.password_hash is None


def test_client_list_customers_scoped(client, db, support_ws, two_customers, make_user):
    a, _ = two_customers
    client.set_user(_make_client_user(db, make_user, a))
    assert {c["name"] for c in client.get(f"{_base(support_ws)}/customers").json()} == {"Acme"}


def test_client_workspace_appears_in_switcher(client, db, support_ws, two_customers, make_user):
    """A client of support_ws (not a member) still sees it in GET /workspaces."""
    a, _ = two_customers
    client.set_user(_make_client_user(db, make_user, a))
    resp = client.get("/api/v1/workspaces")
    assert resp.status_code == 200, resp.text
    slugs = {w["slug"] for w in resp.json()["workspaces"]}
    assert support_ws.slug in slugs
