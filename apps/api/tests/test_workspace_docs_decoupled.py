"""Workspace-level documents & folders decoupled from projects (docs decoupling, atlas #421/#423).

These exercise the FGA-OFF surface (the default in tests, and prod-today): the workspace owner is
a manager and sees/manages everything; a non-member is denied; folders live under a workspace with
no repository; doc-space grant endpoints gate correctly and require FGA. The FGA-ON grant semantics
(non-member with a docs_viewer grant sees docs; a plain member without a grant does not) are proven
by the model tests (app/rbac/model.test.fga.yaml) and validated on qa/prod after re-bootstrap.
"""

import uuid

from app.models.document import Document, DocumentRevision, Folder


def _docs(slug):
    return f"/api/v1/workspaces/{slug}/documents"


def _folders(slug):
    return f"/api/v1/workspaces/{slug}/folders"


def _grants(slug):
    return f"/api/v1/workspaces/{slug}/doc-grants"


DOC_BODY = {
    "title": "WS Doc",
    "content_json": {"type": "doc", "content": []},
    "content_html": "<p>hi</p>",
    "content_text": "hi",
}


# ── Workspace documents (project-independent) ──────────────────────────────


def test_create_workspace_document_has_workspace_and_no_repo(client, support_ws, db):
    r = client.post(_docs(support_ws.slug), json=DOC_BODY)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["workspace_id"] == str(support_ws.id)
    assert body["repository_id"] is None
    doc = db.query(Document).filter(Document.id == body["id"]).first()
    assert doc.workspace_id == support_ws.id and doc.repository_id is None
    assert doc.current_revision_id is not None  # first revision created


def test_manager_lists_all_workspace_documents(client, support_ws):
    a = client.post(_docs(support_ws.slug), json={**DOC_BODY, "title": "A"})
    b = client.post(_docs(support_ws.slug), json={**DOC_BODY, "title": "B"})
    assert a.status_code == 201 and b.status_code == 201
    listing = client.get(_docs(support_ws.slug))
    assert listing.status_code == 200, listing.text
    titles = {d["title"] for d in listing.json()["documents"]}
    assert {"A", "B"} <= titles


def test_outsider_denied_workspace_documents(client, support_ws, make_user):
    client.set_user(make_user(user_type="human"))  # not the workspace owner, no role
    assert client.get(_docs(support_ws.slug)).status_code == 403
    assert client.post(_docs(support_ws.slug), json=DOC_BODY).status_code == 403


def test_create_document_with_foreign_folder_rejected(client, support_ws, db, owner):
    from app.models.workspace import Workspace

    other = Workspace(name="Other", slug=f"other-{uuid.uuid4().hex[:6]}", owner_id=owner.id)
    db.add(other)
    db.flush()
    foreign = Folder(workspace_id=other.id, name="F", path="F")
    db.add(foreign)
    db.flush()
    r = client.post(_docs(support_ws.slug), json={**DOC_BODY, "folder_id": str(foreign.id)})
    assert r.status_code == 404


# ── Workspace folders (project-independent) ────────────────────────────────


def test_create_and_list_workspace_folder(client, support_ws, db):
    r = client.post(_folders(support_ws.slug), json={"name": "Knowledge"})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["workspace_id"] == str(support_ws.id)
    assert body["repository_id"] is None
    assert body["path"].startswith("Knowledge") and "." not in body["path"]  # root, id-suffixed label
    f = db.query(Folder).filter(Folder.id == body["id"]).first()
    assert f.workspace_id == support_ws.id and f.repository_id is None

    listing = client.get(_folders(support_ws.slug))
    assert listing.status_code == 200
    assert body["id"] in {x["id"] for x in listing.json()}


def test_folder_nesting_contents_and_doc_placement(client, support_ws):
    parent = client.post(_folders(support_ws.slug), json={"name": "Parent"}).json()
    child = client.post(_folders(support_ws.slug), json={"name": "Child", "parent_id": parent["id"]})
    assert child.status_code == 201, child.text
    child = child.json()
    assert child["path"].startswith(parent["path"] + ".")  # nested directly under Parent

    doc = client.post(_docs(support_ws.slug), json={**DOC_BODY, "folder_id": child["id"]})
    assert doc.status_code == 201, doc.text

    contents = client.get(f"{_folders(support_ws.slug)}/{child['id']}/contents")
    assert contents.status_code == 200, contents.text
    cbody = contents.json()
    assert doc.json()["id"] in {d["id"] for d in cbody["documents"]}

    pcontents = client.get(f"{_folders(support_ws.slug)}/{parent['id']}/contents").json()
    assert child["id"] in {f["id"] for f in pcontents["folders"]}


def test_duplicate_folder_name_conflicts(client, support_ws):
    assert client.post(_folders(support_ws.slug), json={"name": "Dup"}).status_code == 201
    assert client.post(_folders(support_ws.slug), json={"name": "Dup"}).status_code == 409


def test_delete_folder_guards_then_succeeds(client, support_ws):
    # A folder holding a document cannot be deleted (409).
    full = client.post(_folders(support_ws.slug), json={"name": "ToDelete"}).json()
    assert client.post(_docs(support_ws.slug), json={**DOC_BODY, "folder_id": full["id"]}).status_code == 201
    assert client.delete(f"{_folders(support_ws.slug)}/{full['id']}").status_code == 409
    # An empty folder deletes cleanly (204).
    empty = client.post(_folders(support_ws.slug), json={"name": "EmptyOne"}).json()
    assert client.delete(f"{_folders(support_ws.slug)}/{empty['id']}").status_code == 204


def test_rename_workspace_folder(client, support_ws):
    f = client.post(_folders(support_ws.slug), json={"name": "OldName"}).json()
    r = client.patch(f"{_folders(support_ws.slug)}/{f['id']}", json={"name": "NewName"})
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "NewName"
    assert r.json()["path"].startswith("NewName") and "." not in r.json()["path"]  # root, id-suffixed


# ── Workspace doc-space grants (FGA-only; gate + authz) ────────────────────


def test_doc_grants_list_empty_and_requires_fga_to_write(client, support_ws):
    # Manager (owner) can view; FGA off → no explicit grants.
    got = client.get(_grants(support_ws.slug))
    assert got.status_code == 200 and got.json() == []
    # Writing a grant requires FGA enabled.
    r = client.post(_grants(support_ws.slug), json={"username": "someone", "role": "viewer"})
    assert r.status_code == 400


def test_doc_grants_non_manager_forbidden(client, support_ws, make_user):
    client.set_user(make_user(user_type="human"))
    assert client.get(_grants(support_ws.slug)).status_code == 403
    assert client.post(_grants(support_ws.slug), json={"username": "x", "role": "viewer"}).status_code == 403


def test_doc_grants_bad_role_rejected(client, support_ws):
    r = client.post(_grants(support_ws.slug), json={"username": "x", "role": "admin"})
    assert r.status_code == 422


# ── Project Docs tab as a derived (issue-linked) view ──────────────────────


def test_project_linked_documents_are_derived_from_issues(
    client, repo, owner, make_spec_doc, make_issue, link_issue_doc, make_section, db
):
    linked = make_spec_doc()          # linked via issue↔document
    via_section = make_spec_doc()     # linked via a spec section's linked_issue_id
    unlinked = make_spec_doc()        # not linked to any issue → excluded
    issue = make_issue()
    link_issue_doc(issue, linked)
    sec = make_section(via_section)
    sec.linked_issue_id = issue.id
    db.flush()

    r = client.get(f"/api/v1/repos/{owner.username}/{repo.name}/documents/linked")
    assert r.status_code == 200, r.text
    ids = {d["id"] for d in r.json()["documents"]}
    assert str(linked.id) in ids
    assert str(via_section.id) in ids
    assert str(unlinked.id) not in ids


# ── Reader opens ANY workspace doc, incl. repo-bound (atlas #437 — hub click 404 fix) ──


def _make_ws_doc(db, workspace, owner, *, repository_id=None):
    doc = Document(
        title="Repo-bound WS doc",
        workspace_id=workspace.id,
        repository_id=repository_id,
        author_id=owner.id,
    )
    db.add(doc); db.flush()
    rev = DocumentRevision(
        document_id=doc.id, revision_number=1, editor_id=owner.id, title=doc.title,
        content_json={"type": "doc", "content": []}, content_html="<p>body</p>", content_text="body",
    )
    db.add(rev); db.flush()
    doc.current_revision_id = rev.id
    db.flush()
    return doc


def test_reader_opens_repo_bound_workspace_document(client, support_ws, repo, owner, db):
    # A doc homed in the workspace but still bound to a project (the case the hub surfaces but the
    # old repo-less-only reader 404'd). Manager (owner) opens it → 200 with content + repository_id.
    doc = _make_ws_doc(db, support_ws, owner, repository_id=repo.id)
    r = client.get(f"{_docs(support_ws.slug)}/{doc.id}")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["id"] == str(doc.id)
    assert body["repository_id"] == str(repo.id)
    assert body["current_revision"]["content_html"] == "<p>body</p>"


def test_reader_opens_repoless_workspace_document(client, support_ws, owner, db):
    doc = _make_ws_doc(db, support_ws, owner, repository_id=None)
    r = client.get(f"{_docs(support_ws.slug)}/{doc.id}")
    assert r.status_code == 200, r.text
    assert r.json()["repository_id"] is None


def test_reader_404_for_doc_not_in_workspace(client, support_ws):
    assert client.get(f"{_docs(support_ws.slug)}/{uuid.uuid4()}").status_code == 404


# ── Per-doc / per-folder sharing at the workspace scope (atlas #437) ──────────


def test_ws_document_share_lifecycle_as_manager(client, support_ws, owner, db, make_user):
    doc = _make_ws_doc(db, support_ws, owner, repository_id=None)
    target = make_user(username="ws_share_t")
    base = f"{_docs(support_ws.slug)}/{doc.id}/shares"
    assert client.post(base, json={"username": target.username, "role": "viewer"}).status_code == 201
    rows = client.get(base).json()
    assert any(r["username"] == target.username and r["role"] == "viewer" for r in rows)
    assert client.post(base, json={"username": target.username, "role": "editor"}).status_code == 201  # upgrade
    assert client.delete(f"{base}/{target.id}").status_code == 204
    assert not any(r.get("username") == target.username for r in client.get(base).json())


def test_ws_folder_share_as_manager(client, support_ws, owner, db, make_user):
    f = Folder(workspace_id=support_ws.id, name="ShareF", path="ShareF")
    db.add(f); db.flush()
    target = make_user(username="ws_fshare_t")
    base = f"{_folders(support_ws.slug)}/{f.id}/shares"
    assert client.post(base, json={"username": target.username, "role": "editor"}).status_code == 201
    assert any(r["username"] == target.username for r in client.get(base).json())


def test_ws_document_share_author_can_manage(client, support_ws, owner, db, make_user):
    author = make_user(username="ws_author")  # not a workspace member/manager
    doc = _make_ws_doc(db, support_ws, author, repository_id=None)
    client.set_user(author)
    assert client.get(f"{_docs(support_ws.slug)}/{doc.id}/shares").status_code == 200


def test_ws_document_share_forbidden_for_outsider(client, support_ws, owner, db, make_user):
    doc = _make_ws_doc(db, support_ws, owner, repository_id=None)
    client.set_user(make_user(username="ws_outsider"))
    base = f"{_docs(support_ws.slug)}/{doc.id}/shares"
    assert client.get(base).status_code == 403
    assert client.post(base, json={"username": "x", "role": "viewer"}).status_code == 403


def test_ws_folder_share_requires_manager(client, support_ws, owner, db, make_user):
    f = Folder(workspace_id=support_ws.id, name="ShareF2", path="ShareF2")
    db.add(f); db.flush()
    client.set_user(make_user(username="ws_nonmgr"))
    assert client.get(f"{_folders(support_ws.slug)}/{f.id}/shares").status_code == 403


def test_ws_share_team_and_public_require_fga(client, support_ws, owner, db):
    doc = _make_ws_doc(db, support_ws, owner, repository_id=None)
    base = f"{_docs(support_ws.slug)}/{doc.id}/shares"
    assert client.post(base, json={"team_id": str(uuid.uuid4()), "role": "viewer"}).status_code == 400
    assert client.post(base, json={"public": True, "role": "viewer"}).status_code == 400


# ── Workspace document rename / move / delete (atlas #437 follow-up) ───────────


def test_rename_workspace_document(client, support_ws, owner, db):
    doc = _make_ws_doc(db, support_ws, owner, repository_id=None)
    r = client.patch(f"{_docs(support_ws.slug)}/{doc.id}", json={"title": "Renamed WS Doc"})
    assert r.status_code == 200, r.text
    assert r.json()["title"] == "Renamed WS Doc"
    db.refresh(doc)
    assert doc.title == "Renamed WS Doc"


def test_rename_workspace_document_empty_title_rejected(client, support_ws, owner, db):
    doc = _make_ws_doc(db, support_ws, owner, repository_id=None)
    assert client.patch(f"{_docs(support_ws.slug)}/{doc.id}", json={"title": "   "}).status_code == 422


def test_move_workspace_document_between_folder_and_root(client, support_ws, owner, db):
    doc = _make_ws_doc(db, support_ws, owner, repository_id=None)
    folder = client.post(_folders(support_ws.slug), json={"name": "Dest"}).json()
    # Into a folder.
    r = client.patch(f"{_docs(support_ws.slug)}/{doc.id}", json={"folder_id": folder["id"]})
    assert r.status_code == 200, r.text
    db.refresh(doc)
    assert str(doc.folder_id) == folder["id"]
    # Back to root (explicit null).
    r = client.patch(f"{_docs(support_ws.slug)}/{doc.id}", json={"folder_id": None})
    assert r.status_code == 200, r.text
    db.refresh(doc)
    assert doc.folder_id is None


def test_move_workspace_document_foreign_folder_rejected(client, support_ws, owner, db):
    from app.models.workspace import Workspace

    doc = _make_ws_doc(db, support_ws, owner, repository_id=None)
    other = Workspace(name="Other2", slug=f"other-{uuid.uuid4().hex[:6]}", owner_id=owner.id)
    db.add(other); db.flush()
    foreign = Folder(workspace_id=other.id, name="FF", path="FF")
    db.add(foreign); db.flush()
    r = client.patch(f"{_docs(support_ws.slug)}/{doc.id}", json={"folder_id": str(foreign.id)})
    assert r.status_code == 404


def test_patch_document_not_in_workspace_404(client, support_ws):
    assert client.patch(f"{_docs(support_ws.slug)}/{uuid.uuid4()}", json={"title": "X"}).status_code == 404


def test_delete_workspace_document_succeeds(client, support_ws, owner, db):
    from app.models.document import Document as _Doc

    doc = _make_ws_doc(db, support_ws, owner, repository_id=None)
    doc_id = doc.id
    assert client.delete(f"{_docs(support_ws.slug)}/{doc_id}").status_code == 204
    assert db.query(_Doc).filter(_Doc.id == doc_id).first() is None


def test_delete_workspace_document_blocked_when_user_shared(client, support_ws, owner, db, make_user):
    doc = _make_ws_doc(db, support_ws, owner, repository_id=None)
    target = make_user(username="ws_del_share_t")
    share = client.post(f"{_docs(support_ws.slug)}/{doc.id}/shares",
                        json={"username": target.username, "role": "viewer"})
    assert share.status_code == 201, share.text
    # A doc shared with specific users can't be hard-deleted — deprecate instead.
    assert client.delete(f"{_docs(support_ws.slug)}/{doc.id}").status_code == 409


def test_delete_workspace_document_blocked_when_locked(client, support_ws, owner, db):
    doc = _make_ws_doc(db, support_ws, owner, repository_id=None)
    doc.is_locked = True
    db.flush()
    assert client.delete(f"{_docs(support_ws.slug)}/{doc.id}").status_code == 409


def test_delete_workspace_document_blocked_under_legal_hold(client, support_ws, owner, db):
    doc = _make_ws_doc(db, support_ws, owner, repository_id=None)
    doc.legal_hold = True
    db.flush()
    assert client.delete(f"{_docs(support_ws.slug)}/{doc.id}").status_code == 409


def test_delete_workspace_document_outsider_forbidden(client, support_ws, owner, db, make_user):
    doc = _make_ws_doc(db, support_ws, owner, repository_id=None)
    client.set_user(make_user(username="ws_del_outsider"))
    assert client.delete(f"{_docs(support_ws.slug)}/{doc.id}").status_code == 403
    assert client.patch(f"{_docs(support_ws.slug)}/{doc.id}", json={"title": "X"}).status_code == 403
