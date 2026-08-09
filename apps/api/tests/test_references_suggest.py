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


def test_suggest_is_workspace_wide(client, db, owner, repo, support_ws):
    """Issues in a SIBLING repo of the same workspace are referenceable, linked to their own repo."""
    from app.models.repository import Repository, RepositoryVisibility
    from app.models.issue import Issue, IssueState

    repo.workspace_id = support_ws.id                      # current repo joins the workspace
    other = Repository(owner_id=owner.id, name=f"r2-{support_ws.slug}",
                       visibility=RepositoryVisibility.PRIVATE, workspace_id=support_ws.id)
    db.add(other)
    db.flush()
    iss = Issue(repository_id=other.id, number=7, title="Cross-project refund fix",
                author_id=owner.id, state=IssueState.OPEN)
    db.add(iss)
    db.flush()

    r = client.get(f"/api/v1/repos/{owner.username}/{repo.name}/mentions/suggest?q=refund&types=issue")
    assert r.status_code == 200, r.text
    match = [i for i in r.json()["items"] if "Cross-project refund fix" in i["label"]]
    assert match, r.json()["items"]
    assert match[0]["href"] == f"/{owner.username}/{other.name}/issues/7"   # linked to ITS OWN repo
    assert other.name in match[0]["sublabel"]                               # shows the project
