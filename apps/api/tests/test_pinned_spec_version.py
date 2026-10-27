"""Agents work against the spec version their issue was linked to (agent-safety hardening D):
get_issue_context serves the pinned revision and reports spec_drift; documents can be read by
version number and two versions diffed.

DB-backed; skips when the dev Postgres is unreachable (conftest)."""
from __future__ import annotations

from sqlalchemy import update

from app.models.document import DocumentRevision
from app.models.reference import issue_document_table


def _rev(db, doc, number, text):
    rev = DocumentRevision(document_id=doc.id, revision_number=number, editor_id=doc.author_id,
                           title=doc.title, content_json={"type": "doc", "content": []},
                           content_html="", content_text=text)
    db.add(rev); db.flush()
    return rev


def _pin(db, issue, doc, rev):
    db.execute(update(issue_document_table)
               .where(issue_document_table.c.issue_id == issue.id,
                      issue_document_table.c.document_id == doc.id)
               .values(is_primary=True, linked_revision_id=rev.id))
    db.flush()


V2 = "# Checkout\n\nPay by card.\n\n## Refunds\n\nWithin 30 days.\n"
V4 = "# Checkout\n\nPay by card or wallet.\n\n## Refunds\n\nWithin 14 days.\n\n## Tax\n\nShown as a line.\n"


def _base(repo):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}"


def test_context_serves_pinned_version_and_drift(client, db, repo, make_issue, make_spec_doc, link_issue_doc):
    doc = make_spec_doc()                    # v1 live
    v2 = _rev(db, doc, 2, V2)
    v4 = _rev(db, doc, 4, V4)
    doc.current_revision_id = v4.id; db.flush()
    issue = make_issue()
    link_issue_doc(issue, doc)
    _pin(db, issue, doc, v2)
    ctx = client.get(f"{_base(repo)}/agent/context", params={"issue_number": issue.number}).json()
    spec = next(s for s in ctx["linked_specs"] if s["document_id"] == str(doc.id))
    assert spec["revision_shown"] == 2 and "30 days" in spec["content"]
    drift = spec["spec_drift"]
    assert drift["pinned"] == 2 and drift["live"] == 4
    assert drift["summary_of_changes"]["added"] == 1          # the new Tax section
    assert ctx["spec_drift"] and ctx["spec_drift"][0]["live"] == 4


def test_context_without_pin_uses_live_and_no_drift(client, db, repo, make_issue, make_spec_doc, link_issue_doc):
    doc = make_spec_doc()
    issue = make_issue()
    link_issue_doc(issue, doc)
    ctx = client.get(f"{_base(repo)}/agent/context", params={"issue_number": issue.number}).json()
    spec = next(s for s in ctx["linked_specs"] if s["document_id"] == str(doc.id))
    assert spec["pinned_revision"] is None and spec["revision_shown"] == spec["live_revision"]
    assert spec["spec_drift"] is None and ctx["spec_drift"] == []


def test_get_document_by_revision_number(client, db, repo, make_spec_doc):
    doc = make_spec_doc()
    _rev(db, doc, 2, V2)
    r = client.get(f"{_base(repo)}/documents/{doc.id}", params={"revision_number": 2})
    assert r.status_code == 200 and "30 days" in r.json()["current_revision"]["content_text"]
    assert client.get(f"{_base(repo)}/documents/{doc.id}", params={"revision_number": 9}).status_code == 404


def test_draft_is_never_returned_by_number(client, db, repo, make_spec_doc):
    doc = make_spec_doc()
    draft = _rev(db, doc, 2, "draft text")
    doc.draft_revision_id = draft.id; db.flush()
    assert client.get(f"{_base(repo)}/documents/{doc.id}", params={"revision_number": 2}).status_code == 404


def test_diff_two_versions(client, db, repo, make_spec_doc):
    doc = make_spec_doc()
    _rev(db, doc, 2, V2)
    _rev(db, doc, 4, V4)
    r = client.get(f"{_base(repo)}/documents/{doc.id}/revisions/diff",
                   params={"from_revision": 2, "to_revision": 4})
    assert r.status_code == 200, r.text
    j = r.json()
    assert "-Within 30 days." in j["diff"] and "+Within 14 days." in j["diff"] and j["truncated"] is False
    assert j["sections"]["added"] == 1 and j["sections"]["modified"] >= 1


def test_diff_respects_size_budget():
    from app.services.revision_diff import unified_diff
    old = "\n".join(f"line {i}" for i in range(5000))
    diff, truncated = unified_diff(old, "", from_label="a", to_label="b", max_chars=1000)
    assert truncated is True and len(diff) == 1000
