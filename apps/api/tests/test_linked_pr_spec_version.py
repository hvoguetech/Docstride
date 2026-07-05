"""PR ↔ spec-version traceability (atlas #180).

A linked PR is stamped at link time with the spec document + revision it was built
against (the issue's primary linked spec — same pick runs use). Covered here:

* link stamps spec_document_id + spec_revision_id when the issue has a linked spec,
* no linked spec -> both NULL, link still succeeds,
* the response exposes spec_revision_number + a derived spec_is_stale,
* staleness flips once the doc advances to a new revision,
* the by-revision read path (/documents/{doc_id}/pull-requests?revision=N),
* re-linking preserves the originally-stamped revision (only stamps when NULL).
"""

from app.models.document import DocumentRevision


def _prs_url(owner, repo, number):
    return f"/api/v1/repos/{owner.username}/{repo.name}/issues/{number}/prs"


def _doc_prs_url(owner, repo, doc_id):
    return f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc_id}/pull-requests"


def _link_body(pr_number=1):
    return {
        "github_pr_number": pr_number,
        "github_pr_url": f"https://github.com/x/y/pull/{pr_number}",
        "title": f"PR {pr_number}",
        "state": "open",
    }


def _bump_revision(db, doc, n=2):
    rev = DocumentRevision(
        document_id=doc.id, revision_number=n, editor_id=doc.author_id, title=doc.title,
        content_json={"type": "doc", "content": []}, content_html="<p></p>", content_text=f"v{n}",
    )
    db.add(rev)
    db.flush()
    doc.current_revision_id = rev.id
    db.flush()
    return rev


def test_link_stamps_spec_when_issue_has_linked_spec(client, owner, repo, make_issue, make_spec_doc, link_issue_doc):
    doc = make_spec_doc(readiness="draft")
    issue = make_issue()
    link_issue_doc(issue, doc)
    r = client.post(_prs_url(owner, repo, issue.number), json=_link_body())
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["spec_document_id"] == str(doc.id)
    assert body["spec_revision_id"] == str(doc.current_revision_id)
    assert body["spec_revision_number"] == 1
    assert body["spec_is_stale"] is False


def test_link_without_spec_leaves_null(client, owner, repo, make_issue):
    issue = make_issue()
    r = client.post(_prs_url(owner, repo, issue.number), json=_link_body())
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["spec_document_id"] is None
    assert body["spec_revision_id"] is None
    assert body["spec_revision_number"] is None
    assert body["spec_is_stale"] is None


def test_stale_flag_flips_after_new_revision(client, owner, repo, make_issue, make_spec_doc, link_issue_doc, db):
    doc = make_spec_doc(readiness="draft")
    issue = make_issue()
    link_issue_doc(issue, doc)
    client.post(_prs_url(owner, repo, issue.number), json=_link_body())

    _bump_revision(db, doc, n=2)  # doc advances past the PR's stamped revision

    r = client.get(_prs_url(owner, repo, issue.number))
    assert r.status_code == 200, r.text
    pr = r.json()[0]
    assert pr["spec_revision_number"] == 1
    assert pr["spec_is_stale"] is True


def test_by_revision_read_path(client, owner, repo, make_issue, make_spec_doc, link_issue_doc, db):
    doc = make_spec_doc(readiness="draft")
    issue = make_issue()
    link_issue_doc(issue, doc)
    client.post(_prs_url(owner, repo, issue.number), json=_link_body(7))

    # All PRs for the doc.
    r = client.get(_doc_prs_url(owner, repo, doc.id))
    assert r.status_code == 200, r.text
    assert r.json()["total"] == 1
    assert r.json()["items"][0]["github_pr_number"] == 7

    # Filtered to revision 1 (where the PR was stamped) -> present.
    r1 = client.get(_doc_prs_url(owner, repo, doc.id) + "?revision=1")
    assert r1.json()["total"] == 1

    # A revision that has no PRs stamped against it -> empty (and no 500).
    _bump_revision(db, doc, n=2)
    r2 = client.get(_doc_prs_url(owner, repo, doc.id) + "?revision=2")
    assert r2.json()["total"] == 0


def test_relink_preserves_stamped_revision(client, owner, repo, make_issue, make_spec_doc, link_issue_doc, db):
    doc = make_spec_doc(readiness="draft")
    issue = make_issue()
    link_issue_doc(issue, doc)
    r1 = client.post(_prs_url(owner, repo, issue.number), json=_link_body(3))
    original_rev = r1.json()["spec_revision_id"]

    _bump_revision(db, doc, n=2)  # doc moves on

    # Re-link the same PR (same number) -> 200, and the stamped revision is unchanged
    # (it reflects what the work targeted, not the doc's latest).
    r2 = client.post(_prs_url(owner, repo, issue.number), json={**_link_body(3), "title": "PR 3 (updated)"})
    assert r2.status_code == 200, r2.text
    assert r2.json()["spec_revision_id"] == original_rev
    assert r2.json()["spec_is_stale"] is True  # now stale relative to the advanced doc
