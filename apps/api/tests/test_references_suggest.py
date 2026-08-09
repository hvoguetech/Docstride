"""Unified @-typeahead: /mentions/suggest returns people + issues + docs with ready-to-insert refs.

The value is inline reference to the artifacts we own (no leaving the box to copy a URL)."""


def test_suggest_returns_people_issues_docs(client, db, owner, repo, make_issue, make_spec_doc):
    iss = make_issue()
    iss.title = "Refund threshold bug"
    doc = make_spec_doc()
    doc.title = "Refund Policy"
    db.flush()

    r = client.get(f"/api/v1/repos/{owner.username}/{repo.name}/mentions/suggest?q=refund")
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    types = {i["type"] for i in items}
    assert "issue" in types and "doc" in types

    issue_item = next(i for i in items if i["type"] == "issue")
    assert f"/issues/{iss.number}" in issue_item["insert"]          # inserts a clickable link
    assert issue_item["href"].endswith(f"/issues/{iss.number}")

    doc_item = next(i for i in items if i["type"] == "doc")
    assert "Refund Policy" in doc_item["insert"]
    assert f"/docs/{doc.id}" in doc_item["insert"]


def test_suggest_issue_by_number(client, db, owner, repo, make_issue):
    iss = make_issue()
    r = client.get(f"/api/v1/repos/{owner.username}/{repo.name}/mentions/suggest?q={iss.number}")
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert any(i["type"] == "issue" and f"#{iss.number}" in i["label"] for i in items)


def test_suggest_back_compat_users_key(client, owner, repo):
    """The legacy {users:[...]} shape stays for existing callers."""
    r = client.get(f"/api/v1/repos/{owner.username}/{repo.name}/mentions/suggest?q=")
    assert r.status_code == 200
    body = r.json()
    assert "users" in body and "items" in body


def test_suggest_types_filter_scopes_to_issues(client, db, owner, repo, make_issue, make_spec_doc):
    """The '#' fast path passes types=issue → only issues (no people/docs)."""
    make_issue()
    make_spec_doc()
    db.flush()
    r = client.get(f"/api/v1/repos/{owner.username}/{repo.name}/mentions/suggest?q=&types=issue")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["items"] and all(i["type"] == "issue" for i in body["items"])
    assert body["users"] == []
