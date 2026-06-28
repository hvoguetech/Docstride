"""Per-customer custom fields — catalog CRUD, catalog-validated ticket values, JSONB filter."""

import pytest

from app.models.support import SupportCustomer, SupportTicket, SupportCustomFieldDef
from app.services.custom_fields import validate_custom_fields, CustomFieldError


@pytest.fixture()
def customer(db, support_ws):
    c = SupportCustomer(name="Acme", workspace_id=support_ws.id)
    db.add(c)
    db.flush()
    return c


def _base(ws, cid):
    return f"/api/v1/workspaces/{ws.slug}/support/customers/{cid}/fields"


# --- validation (service) ---

def test_validate_rejects_unknown_key(db, customer):
    with pytest.raises(CustomFieldError):
        validate_custom_fields(db, customer.id, {"nope": "x"})


def test_validate_coerces_and_checks_select(db, customer):
    db.add(SupportCustomFieldDef(customer_id=customer.id, key="region", label="Region",
                                 field_type="select", options=["EU", "US"]))
    db.add(SupportCustomFieldDef(customer_id=customer.id, key="seats", label="Seats", field_type="number"))
    db.flush()
    cleaned = validate_custom_fields(db, customer.id, {"region": "EU", "seats": "12"})
    assert cleaned == {"region": "EU", "seats": 12.0}
    with pytest.raises(CustomFieldError):
        validate_custom_fields(db, customer.id, {"region": "APAC"})  # not an option


def test_validate_required(db, customer):
    db.add(SupportCustomFieldDef(customer_id=customer.id, key="sla", label="SLA",
                                 field_type="text", required=True))
    db.flush()
    with pytest.raises(CustomFieldError):
        validate_custom_fields(db, customer.id, {}, require_all=True)


# --- endpoints ---

def test_catalog_crud_and_select_requires_options(client, db, support_ws, customer):
    # select without options → 422
    bad = client.put(_base(support_ws, customer.id),
                     json={"key": "region", "label": "Region", "field_type": "select"})
    assert bad.status_code == 422
    # valid def
    ok = client.put(_base(support_ws, customer.id),
                    json={"key": "region", "label": "Region", "field_type": "select", "options": ["EU", "US"]})
    assert ok.status_code == 200, ok.text
    listed = client.get(_base(support_ws, customer.id)).json()
    assert [f["key"] for f in listed] == ["region"]


def test_set_ticket_custom_fields_validated(client, db, support_ws, customer):
    client.put(_base(support_ws, customer.id),
               json={"key": "region", "label": "Region", "field_type": "select", "options": ["EU", "US"]})
    t = SupportTicket(customer_id=customer.id, channel="slack", source_message_id="cf-1",
                      body_normalized="x", status="open")
    db.add(t); db.flush()
    base = f"/api/v1/workspaces/{support_ws.slug}/support/tickets/{t.id}/custom-fields"
    # invalid value → 422
    assert client.patch(base, json={"custom_fields": {"region": "APAC"}}).status_code == 422
    # valid
    resp = client.patch(base, json={"custom_fields": {"region": "EU"}})
    assert resp.status_code == 200, resp.text
    assert resp.json()["custom_fields"] == {"region": "EU"}


def test_filter_tickets_by_custom_field(client, db, support_ws, customer):
    for i, region in enumerate(["EU", "US"]):
        db.add(SupportTicket(customer_id=customer.id, channel="slack", source_message_id=f"f-{i}",
                             body_normalized="x", status="open", custom_fields={"region": region}))
    db.flush()
    resp = client.get(f"/api/v1/workspaces/{support_ws.slug}/support/tickets?cf=" + '{"region":"EU"}')
    assert resp.status_code == 200, resp.text
    regions = {t["custom_fields"]["region"] for t in resp.json()}
    assert regions == {"EU"}
