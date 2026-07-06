"""Manual ticket creation — the non-connector intake path (atlas #197).

Tickets used to be created ONLY by inbound connectors. This adds
POST /workspaces/{slug}/support/tickets (channel='manual'): staff may log a ticket for any
customer in the workspace; a client may submit for their own account (inferred when they
belong to exactly one) and is blocked from filing for an account they don't belong to.
custom_fields are validated against the customer's catalog.
"""

import pytest

from app.models.support import (
    SupportCustomer,
    SupportCustomerMember,
    SupportCustomFieldDef,
)


@pytest.fixture()
def two_customers(db, support_ws):
    a = SupportCustomer(name="Acme", workspace_id=support_ws.id)
    b = SupportCustomer(name="Beta", workspace_id=support_ws.id)
    db.add_all([a, b])
    db.flush()
    return a, b


def _client_of(db, make_user, *customers):
    u = make_user(user_type="human")
    for c in customers:
        db.add(SupportCustomerMember(customer_id=c.id, user_id=u.id))
    db.flush()
    return u


def _base(ws):
    return f"/api/v1/workspaces/{ws.slug}/support"


def test_staff_logs_ticket_for_customer(client, db, support_ws, two_customers):
    # default client-fixture user owns support_ws → staff
    a, _ = two_customers
    resp = client.post(f"{_base(support_ws)}/tickets",
                       json={"customer_id": str(a.id), "subject": "Phone call", "body": "Login broken"})
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["channel"] == "manual"
    assert body["status"] == "open"
    assert body["subject"] == "Phone call"
    assert body["source_message_id"].startswith("manual:")

    listed = client.get(f"{_base(support_ws)}/tickets?customer_id={a.id}").json()
    assert any(t["id"] == body["id"] and t["channel"] == "manual" for t in listed)


def test_staff_must_specify_customer(client, support_ws, two_customers):
    resp = client.post(f"{_base(support_ws)}/tickets", json={"body": "no customer given"})
    assert resp.status_code == 400


def test_client_submit_infers_single_account(client, db, support_ws, two_customers, make_user):
    a, _ = two_customers
    client.set_user(_client_of(db, make_user, a))
    resp = client.post(f"{_base(support_ws)}/tickets", json={"body": "my app is down"})
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["customer_id"] == str(a.id)
    assert body["channel"] == "manual"


def test_client_cannot_file_for_other_account(client, db, support_ws, two_customers, make_user):
    a, b = two_customers
    client.set_user(_client_of(db, make_user, a))
    resp = client.post(f"{_base(support_ws)}/tickets",
                       json={"customer_id": str(b.id), "body": "not my account"})
    assert resp.status_code == 403


def test_multi_account_client_must_disambiguate(client, db, support_ws, two_customers, make_user):
    a, b = two_customers
    client.set_user(_client_of(db, make_user, a, b))
    # Ambiguous → 400
    assert client.post(f"{_base(support_ws)}/tickets", json={"body": "which account?"}).status_code == 400
    # Explicit own account → created
    ok = client.post(f"{_base(support_ws)}/tickets", json={"customer_id": str(a.id), "body": "this one"})
    assert ok.status_code == 201, ok.text


def test_custom_fields_validated_against_catalog(client, db, support_ws, two_customers):
    a, _ = two_customers
    db.add(SupportCustomFieldDef(customer_id=a.id, key="severity", label="Severity", field_type="number"))
    db.flush()
    resp = client.post(f"{_base(support_ws)}/tickets",
                       json={"customer_id": str(a.id), "body": "x",
                             "custom_fields": {"severity": "not-a-number"}})
    assert resp.status_code == 422


def test_non_member_stranger_gets_403(client, db, support_ws, two_customers, make_user):
    # A human with no staff role and no customer membership has no support access at all.
    a, _ = two_customers
    client.set_user(make_user(user_type="human"))
    resp = client.post(f"{_base(support_ws)}/tickets",
                       json={"customer_id": str(a.id), "body": "stranger"})
    assert resp.status_code == 403
