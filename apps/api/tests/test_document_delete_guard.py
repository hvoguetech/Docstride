"""Soft-delete-only invariant for shared specs (atlas #259 follow-up).

A document that is shared beyond its repo — workspace-scoped (promoted) or shared with specific
users — must not be hard-deleted; it can only be deprecated (soft delete) so history survives for
everyone who can see it. Repo-private, unpicked-up drafts may still be hard-deleted. Runs against
dev Postgres via the client/db fixtures (client authenticates as the repo owner).
"""
from app.models.document_share import DocumentShare


def _del(client, owner, repo, doc):
    return client.delete(f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}")


def test_repo_only_draft_can_be_hard_deleted(client, owner, repo, make_spec_doc):
    doc = make_spec_doc()  # repo-only, unlocked, no runs, no shares
    assert _del(client, owner, repo, doc).status_code == 204


def test_workspace_scoped_doc_cannot_be_hard_deleted(client, db, owner, repo, make_spec_doc, support_ws):
    doc = make_spec_doc()
    doc.workspace_id = support_ws.id  # promoted to workspace scope
    db.flush()
    resp = _del(client, owner, repo, doc)
    assert resp.status_code == 409
    detail = resp.json()["detail"]
    assert "shared" in detail.lower() and "Deprecate" in detail


def test_doc_shared_with_user_cannot_be_hard_deleted(client, db, owner, repo, make_spec_doc, make_user):
    doc = make_spec_doc()  # repo-only, but shared with a specific user
    grantee = make_user()
    db.add(DocumentShare(document_id=doc.id, user_id=grantee.id, role="viewer", granted_by=owner.id))
    db.flush()
    resp = _del(client, owner, repo, doc)
    assert resp.status_code == 409
    assert "shared" in resp.json()["detail"].lower()
