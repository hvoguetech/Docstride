"""Per-document / per-folder sharing — viewer (read) vs editor (edit) grants (atlas #259).

Access control → test ALLOW and DENY and that it fails closed. Note: the `client` fixture
neutralises `documents.ensure_repo_access` (so doc tests don't need full RBAC), which means the
endpoint READ path can't exercise membership-denial here. So the read / deny / folder-cascade /
revoke / list-scoping logic is tested directly against `doc_access` (which uses the REAL access
check), and the endpoint tests cover the write/grant surface.
"""

from app.core import doc_access
from app.models.document import Folder
from app.models.document_share import DocumentShare

REV_BODY = {"content_json": {"type": "doc", "content": []}, "content_html": "<p>edited</p>", "content_text": "edited"}


def _doc(owner, repo, doc_id):
    return f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc_id}"


def _shares(owner, repo, doc_id):
    return f"{_doc(owner, repo, doc_id)}/shares"


def _fshares(owner, repo, folder_id):
    return f"/api/v1/repos/{owner.username}/{repo.name}/folders/{folder_id}/shares"


# ── doc_access core (real membership check + share resolution) ──

def test_effective_role_member_vs_nonmember_vs_grant(db, repo, owner, make_spec_doc, make_user):
    doc = make_spec_doc()
    outsider = make_user(username="unit_out")
    assert doc_access.effective_role(db, repo, doc, owner) == "editor"     # repo owner = member
    assert doc_access.effective_role(db, repo, doc, outsider) is None      # non-member, no grant → denied
    db.add(DocumentShare(document_id=doc.id, user_id=outsider.id, role="viewer"))
    db.flush()
    assert doc_access.effective_role(db, repo, doc, outsider) == "viewer"  # grant grants read


def test_folder_grant_cascades_recursively(db, repo, make_spec_doc, make_user):
    parent = Folder(repository_id=repo.id, name="Shared", path="Shared")
    db.add(parent); db.flush()
    child = Folder(repository_id=repo.id, name="Sub", path="Shared.Sub", parent_id=parent.id)
    db.add(child); db.flush()
    d_parent = make_spec_doc(); d_parent.folder_id = parent.id
    d_child = make_spec_doc(); d_child.folder_id = child.id
    d_root = make_spec_doc()
    db.flush()
    viewer = make_user(username="unit_fv")
    db.add(DocumentShare(folder_id=parent.id, user_id=viewer.id, role="viewer"))
    db.flush()
    assert doc_access.share_role(db, d_parent, viewer) == "viewer"   # directly in the folder
    assert doc_access.share_role(db, d_child, viewer) == "viewer"    # in a sub-folder (recursive)
    assert doc_access.share_role(db, d_root, viewer) is None         # not under it


def test_editor_outranks_viewer(db, repo, make_spec_doc, make_user):
    doc = make_spec_doc()
    u = make_user(username="unit_rank")
    db.add(DocumentShare(document_id=doc.id, user_id=u.id, role="editor"))
    db.flush()
    assert doc_access.effective_role(db, repo, doc, u) == "editor"


def test_shared_doc_ids_scoped(db, repo, make_spec_doc, make_user):
    shared = make_spec_doc(); hidden = make_spec_doc()
    u = make_user(username="unit_scope")
    db.add(DocumentShare(document_id=shared.id, user_id=u.id, role="viewer"))
    db.flush()
    ids = doc_access.shared_doc_ids_in_repo(db, repo, u)
    assert shared.id in ids and hidden.id not in ids


# ── endpoint surface (write / grant / revoke / authz) ──

def test_viewer_cannot_write(client, owner, repo, make_spec_doc, make_user):
    doc = make_spec_doc()
    viewer = make_user(username="viewer1")
    assert client.post(_shares(owner, repo, doc.id), json={"username": viewer.username, "role": "viewer"}).status_code == 201
    client.set_user(viewer)
    assert client.post(f"{_doc(owner, repo, doc.id)}/revisions", json=REV_BODY).status_code == 403
    assert client.patch(_doc(owner, repo, doc.id), json={"title": "hijacked"}).status_code == 403


def test_editor_can_write_and_submit(client, owner, repo, make_spec_doc, make_user):
    doc = make_spec_doc()
    editor = make_user(username="editor1")
    assert client.post(_shares(owner, repo, doc.id), json={"username": editor.username, "role": "editor"}).status_code == 201
    client.set_user(editor)
    assert client.post(f"{_doc(owner, repo, doc.id)}/revisions", json=REV_BODY).status_code == 201
    r = client.post(f"{_doc(owner, repo, doc.id)}/request-review", json={"reviewer_usernames": [owner.username]})
    assert r.status_code == 200, r.text


def test_revoke_removes_share(client, owner, repo, make_spec_doc, make_user, db):
    doc = make_spec_doc()
    v = make_user(username="revoked")
    client.post(_shares(owner, repo, doc.id), json={"username": v.username, "role": "viewer"})
    assert doc_access.share_role(db, doc, v) == "viewer"
    assert client.delete(f"{_shares(owner, repo, doc.id)}/{v.id}").status_code == 204
    assert doc_access.share_role(db, doc, v) is None  # access gone immediately


def test_only_authorized_can_grant(client, owner, repo, make_spec_doc, make_user):
    doc = make_spec_doc()
    rando = make_user(username="rando")
    target = make_user(username="target1")
    client.set_user(rando)
    assert client.post(_shares(owner, repo, doc.id), json={"username": target.username, "role": "viewer"}).status_code == 403


def test_bad_role_rejected(client, owner, repo, make_spec_doc, make_user):
    doc = make_spec_doc()
    u = make_user(username="badrole")
    assert client.post(_shares(owner, repo, doc.id), json={"username": u.username, "role": "admin"}).status_code == 422


def test_folder_share_endpoint_and_cascade(client, owner, repo, make_spec_doc, make_user, db):
    parent = Folder(repository_id=repo.id, name="F", path="F")
    db.add(parent); db.flush()
    d = make_spec_doc(); d.folder_id = parent.id; db.flush()
    v = make_user(username="foldergrantee")
    r = client.post(_fshares(owner, repo, parent.id), json={"username": v.username, "role": "editor"})
    assert r.status_code == 201, r.text
    assert doc_access.effective_role(db, repo, d, v) == "editor"  # folder editor grant reaches the doc


def test_share_notifies_grantee_inbox(client, owner, repo, make_spec_doc, make_user, db):
    """Granting a doc share drops a doc_share notification into the grantee's inbox (atlas #272),
    idempotently — a role change re-grant does not duplicate the inbox row."""
    from app.models.mention import Mention
    doc = make_spec_doc()
    grantee = make_user()  # unique username → collision-proof under concurrent runs
    assert client.post(_shares(owner, repo, doc.id),
                       json={"username": grantee.username, "role": "viewer"}).status_code == 201
    m = (db.query(Mention)
         .filter(Mention.source_type == "doc_share", Mention.source_id == doc.id,
                 Mention.mentioned_user_id == grantee.id).first())
    assert m is not None and m.author_id == owner.id
    # Re-grant at a new role → still exactly one inbox row (idempotent per (doc, user)).
    assert client.post(_shares(owner, repo, doc.id),
                       json={"username": grantee.username, "role": "editor"}).status_code == 201
    cnt = (db.query(Mention)
           .filter(Mention.source_type == "doc_share", Mention.source_id == doc.id,
                   Mention.mentioned_user_id == grantee.id).count())
    assert cnt == 1


def test_share_link_claim_on_open_and_revoke(client, owner, repo, make_spec_doc, make_user, db):
    """A share link grants viewer to any signed-in opener (claim-on-open); revoke kills every copy
    (atlas #272). Mint is idempotent (one active link per doc)."""
    doc = make_spec_doc()
    # Owner mints the link (default client user = owner has manage authority).
    r = client.post(f"{_doc(owner, repo, doc.id)}/share-link")
    assert r.status_code == 201, r.text
    token = r.json()["link"]["token"]
    assert token and "/builder?" in r.json()["link"]["url"] and f"s={token}" in r.json()["link"]["url"]
    # Idempotent: minting again returns the SAME link, not a rotated one.
    assert client.post(f"{_doc(owner, repo, doc.id)}/share-link").json()["link"]["token"] == token

    # A different, non-member user redeems it → becomes a viewer.
    outsider = make_user()
    assert doc_access.effective_role(db, repo, doc, outsider) is None
    client.set_user(outsider)
    assert client.post(f"{_doc(owner, repo, doc.id)}/share-link/redeem", json={"token": token}).status_code == 200
    assert doc_access.effective_role(db, repo, doc, outsider) == "viewer"
    # Redeeming again is a harmless no-op (no duplicate grant).
    assert client.post(f"{_doc(owner, repo, doc.id)}/share-link/redeem", json={"token": token}).status_code == 200
    assert db.query(DocumentShare).filter(
        DocumentShare.document_id == doc.id, DocumentShare.user_id == outsider.id).count() == 1

    # Owner disables the link → every copy stops working; a fresh user can't redeem.
    client.set_user(owner)
    assert client.delete(f"{_doc(owner, repo, doc.id)}/share-link").status_code == 204
    other = make_user()
    client.set_user(other)
    assert client.post(f"{_doc(owner, repo, doc.id)}/share-link/redeem", json={"token": token}).status_code == 404
    assert doc_access.effective_role(db, repo, doc, other) is None


def test_share_link_manage_authority_required(client, owner, repo, make_spec_doc, make_user):
    """Only a manager (owner/admin/author) can mint or revoke a share link."""
    doc = make_spec_doc()
    rando = make_user()
    client.set_user(rando)
    assert client.post(f"{_doc(owner, repo, doc.id)}/share-link").status_code == 403
    assert client.delete(f"{_doc(owner, repo, doc.id)}/share-link").status_code == 403


def test_spec_session_shared_conversation(client, owner, repo, make_spec_doc, make_user, db):
    """The spec session is a shared, persisted conversation: any reader posts + replays it,
    authors resolved, ordered by time (atlas #464 P2)."""
    doc = make_spec_doc()
    base = f"{_doc(owner, repo, doc.id)}/session"
    r = client.post(f"{base}/messages", json={"role": "user", "content": "spec the auth flow"})
    assert r.status_code == 201, r.text
    mid = r.json()["id"]
    # A shared viewer sees it on replay and can post their own turn.
    viewer = make_user()
    db.add(DocumentShare(document_id=doc.id, user_id=viewer.id, role="viewer")); db.flush()
    client.set_user(viewer)
    msgs = client.get(f"{base}/messages").json()["messages"]
    assert any(m["id"] == mid and m["content"] == "spec the auth flow" for m in msgs)
    assert client.post(f"{base}/messages", json={"role": "user", "content": "add rate limiting"}).status_code == 201
    # Owner now sees both turns in order, with the viewer's authorship resolved.
    client.set_user(owner)
    msgs = client.get(f"{base}/messages").json()["messages"]
    assert [m["content"] for m in msgs] == ["spec the auth flow", "add rate limiting"]
    assert msgs[1]["author_username"] == viewer.username


def test_spec_session_denied_without_access(client, owner, repo, make_spec_doc, make_user):
    """A non-member with no grant can neither read nor post the session."""
    doc = make_spec_doc()
    outsider = make_user()
    client.set_user(outsider)
    assert client.get(f"{_doc(owner, repo, doc.id)}/session/messages").status_code in (403, 404)
    assert client.post(f"{_doc(owner, repo, doc.id)}/session/messages",
                       json={"content": "hi"}).status_code in (403, 404)
