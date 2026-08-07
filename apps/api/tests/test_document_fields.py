"""Custom document metadata (DMS governance): workspace field definitions + per-doc values."""


def test_field_definition_crud(client, owner, support_ws, db):
    slug = support_ws.slug
    r = client.post(f"/api/v1/workspaces/{slug}/document-fields",
                    json={"key": "owner_dept", "label": "Owning Dept",
                          "field_type": "select", "options": ["Eng", "Legal"], "required": True})
    assert r.status_code == 201, r.text
    fid = r.json()["id"]
    assert r.json()["field_type"] == "select" and r.json()["options"] == ["Eng", "Legal"]

    # duplicate key (same scope) → 409; invalid type → 422
    assert client.post(f"/api/v1/workspaces/{slug}/document-fields",
                       json={"key": "owner_dept", "label": "x"}).status_code == 409
    assert client.post(f"/api/v1/workspaces/{slug}/document-fields",
                       json={"key": "k", "label": "L", "field_type": "bogus"}).status_code == 422

    fields = client.get(f"/api/v1/workspaces/{slug}/document-fields").json()
    assert any(f["key"] == "owner_dept" for f in fields)

    assert client.delete(f"/api/v1/workspaces/{slug}/document-fields/{fid}").status_code == 204
    assert client.get(f"/api/v1/workspaces/{slug}/document-fields").json() == []


def test_category_scoped_fields_include_globals(client, owner, support_ws, db):
    slug = support_ws.slug
    client.post(f"/api/v1/workspaces/{slug}/document-fields", json={"key": "g", "label": "Global"})  # all types
    client.post(f"/api/v1/workspaces/{slug}/document-fields",
                json={"key": "adr_status", "label": "ADR Status", "category_slug": "adr"})
    keys = {f["key"] for f in client.get(f"/api/v1/workspaces/{slug}/document-fields?category=adr").json()}
    assert keys == {"g", "adr_status"}                      # the ADR field + the global one
    keys_other = {f["key"] for f in client.get(f"/api/v1/workspaces/{slug}/document-fields?category=product-spec").json()}
    assert keys_other == {"g"}                              # only the global for a different type


def test_document_properties_set_merge_and_clear(client, owner, repo, make_spec_doc, db):
    doc = make_spec_doc()
    base = f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}"
    r = client.patch(f"{base}/properties", json={"properties": {"owner_dept": "Eng", "review_by": "2026-09-01"}})
    assert r.status_code == 200, r.text
    assert r.json()["properties"] == {"owner_dept": "Eng", "review_by": "2026-09-01"}

    # merge a new key + clear one with null
    r2 = client.patch(f"{base}/properties", json={"properties": {"owner_dept": None, "priority": "high"}})
    assert r2.json()["properties"] == {"review_by": "2026-09-01", "priority": "high"}

    assert client.get(base).json()["properties"]["priority"] == "high"  # doc GET reflects it


def test_doc_detail_includes_workspace_slug(client, owner, repo, support_ws, make_spec_doc, db):
    """The doc detail exposes workspace_slug so the UI can resolve its custom-metadata fields."""
    doc = make_spec_doc()
    doc.workspace_id = support_ws.id
    db.flush()
    got = client.get(f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}").json()
    assert got["workspace_slug"] == support_ws.slug
