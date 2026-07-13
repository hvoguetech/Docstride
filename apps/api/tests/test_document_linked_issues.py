"""GET /documents/{doc_id}/issues — the reverse issue→spec link, with hierarchy for the
spec page's linked-issues tree. Runs against dev Postgres via the client/db fixtures."""
from __future__ import annotations

from app.services import issue_graph


def test_linked_issues_returns_set_with_parent_nesting(
    client, owner, repo, make_issue, make_spec_doc, link_issue_doc, db
):
    doc = make_spec_doc()
    epic = make_issue()
    child = make_issue()
    unrelated = make_issue()  # not linked to the doc → must not appear

    # child rolls up to epic (issue_dependencies type='parent': issue=child, depends_on=epic)
    issue_graph.add_dependency(db, child.id, epic.id, type="parent")
    db.flush()

    link_issue_doc(epic, doc)
    link_issue_doc(child, doc)

    resp = client.get(f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/issues")
    assert resp.status_code == 200
    body = resp.json()
    by = {i["number"]: i for i in body}

    assert set(by) == {epic.number, child.number}          # unrelated issue excluded
    assert by[epic.number]["parent_number"] is None         # epic is a root in this set
    assert by[child.number]["parent_number"] == epic.number  # child nests under the epic
    # each row carries the fields the tree renders
    assert by[child.number]["title"] == child.title
    assert "state" in by[child.number] and "type" in by[child.number]


def test_linked_issues_empty_when_none_linked(client, owner, repo, make_spec_doc):
    doc = make_spec_doc()
    resp = client.get(f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/issues")
    assert resp.status_code == 200
    assert resp.json() == []
