"""Attach whole folders to an issue AT CREATION time (atlas #255 follow-up).

Before this, folders could only be attached to an already-created issue via
POST /issues/{n}/folders/{id}; the create endpoint dropped folders entirely. These
tests drive POST /issues with `folder_ids` and confirm the links land.
(Sibling flow — attach to an existing issue — is covered by test_issue_folder_attach.py.)
"""

from __future__ import annotations

import uuid

from app.models.document import Folder


def _folder(db, repo, name):
    f = Folder(repository_id=repo.id, name=name, path=name, parent_id=None)
    db.add(f)
    db.flush()
    return f


def _create_issue(client, owner, repo, **body):
    return client.post(f"/api/v1/repos/{owner.username}/{repo.name}/issues",
                       json={"title": "issue with folders", **body})


def _attached(client, owner, repo, number):
    r = client.get(f"/api/v1/repos/{owner.username}/{repo.name}/issues/{number}/folders")
    assert r.status_code == 200, r.text
    return r.json()


def test_create_issue_attaches_folder(client, owner, repo, db):
    folder = _folder(db, repo, "Specs")

    resp = _create_issue(client, owner, repo, folder_ids=[str(folder.id)])
    assert resp.status_code == 201, resp.text

    attached = _attached(client, owner, repo, resp.json()["number"])
    assert [f["id"] for f in attached] == [str(folder.id)]


def test_create_issue_without_folders_attaches_none(client, owner, repo):
    resp = _create_issue(client, owner, repo)
    assert resp.status_code == 201, resp.text
    assert _attached(client, owner, repo, resp.json()["number"]) == []


def test_create_issue_drops_unknown_folder_ids(client, owner, repo):
    # A non-existent folder id is silently dropped — not attached, no 500.
    resp = _create_issue(client, owner, repo, folder_ids=[str(uuid.uuid4())])
    assert resp.status_code == 201, resp.text
    assert _attached(client, owner, repo, resp.json()["number"]) == []


def test_create_issue_attaches_multiple_folders(client, owner, repo, db):
    a = _folder(db, repo, "Specs-A")
    b = _folder(db, repo, "Specs-B")
    resp = _create_issue(client, owner, repo, folder_ids=[str(a.id), str(b.id)])
    assert resp.status_code == 201, resp.text
    got = {f["id"] for f in _attached(client, owner, repo, resp.json()["number"])}
    assert got == {str(a.id), str(b.id)}
