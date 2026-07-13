"""Attach a whole folder to an issue — docs resolve recursively (atlas #255).

Dynamic link: attaching a folder pulls in its docs and all nested sub-folders' docs, live.
"""

import uuid
from app.models.document import Folder


def _folder(db, repo, name, parent=None):
    f = Folder(
        repository_id=repo.id, name=name,
        path=name if parent is None else f"{parent.path}.{name}",
        parent_id=parent.id if parent else None,
    )
    db.add(f)
    db.flush()
    return f


def _base(owner, repo, number):
    return f"/api/v1/repos/{owner.username}/{repo.name}/issues/{number}/folders"


def test_attach_resolves_recursively(client, owner, repo, make_issue, make_spec_doc, db):
    issue = make_issue()
    parent = _folder(db, repo, "Specs")
    child = _folder(db, repo, "Sub", parent)
    d1 = make_spec_doc(); d1.folder_id = parent.id
    d2 = make_spec_doc(); d2.folder_id = child.id
    d3 = make_spec_doc()  # root — must NOT be included
    db.flush()

    r = client.post(f"{_base(owner, repo, issue.number)}/{parent.id}")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["document_count"] == 2
    ids = {doc["id"] for doc in body["documents"]}
    assert str(d1.id) in ids and str(d2.id) in ids and str(d3.id) not in ids


def test_attach_idempotent_and_list(client, owner, repo, make_issue, db):
    issue = make_issue()
    f = _folder(db, repo, "F")
    base = _base(owner, repo, issue.number)
    assert client.post(f"{base}/{f.id}").status_code == 200
    assert client.post(f"{base}/{f.id}").status_code == 200  # idempotent
    listed = client.get(base)
    assert listed.status_code == 200
    assert len([x for x in listed.json() if x["id"] == str(f.id)]) == 1


def test_detach(client, owner, repo, make_issue, db):
    issue = make_issue()
    f = _folder(db, repo, "G")
    base = _base(owner, repo, issue.number)
    client.post(f"{base}/{f.id}")
    assert client.delete(f"{base}/{f.id}").status_code == 204
    assert client.get(base).json() == []


def test_unknown_folder_404(client, owner, repo, make_issue):
    issue = make_issue()
    r = client.post(f"{_base(owner, repo, issue.number)}/{uuid.uuid4()}")
    assert r.status_code == 404
