"""Builder cross-project spec switcher (atlas #401)."""


def test_builder_specs_lists_spec_with_project_and_category_fields(client, db, owner, repo, make_spec_doc):
    spec = make_spec_doc()

    r = client.get("/api/v1/builder/specs")
    assert r.status_code == 200, r.text
    body = r.json()

    rows = body["specs"]
    matched = [s for s in rows if s["id"] == str(spec.id)]
    assert matched, rows
    row = matched[0]
    # Each row is stamped with its project (so selecting a spec binds the project) …
    assert row["owner"] == owner.username
    assert row["repo"] == repo.name
    # … and carries readiness + a category field (may be None when uncategorized).
    assert "readiness" in row
    assert "category" in row
