"""Agent-facing folder move: POST /agent/documents/{doc_id}/folder (atlas #251 fix).

The human folder endpoints are get_current_user only, so the ros MCP (agent key) 401'd. This
narrow agent endpoint lets agents file a doc into a folder without opening the whole doc-update
surface. (Auth is get_current_user_or_api_key — the test harness overrides both, so it exercises
the endpoint logic; the real agent-key path is verified live post-deploy.)
"""

from app.models.document import Folder


def _url(owner, repo, doc_id):
    return f"/api/v1/repos/{owner.username}/{repo.name}/agent/documents/{doc_id}/folder"


def test_move_into_folder(client, owner, repo, make_spec_doc, agent_user, db):
    doc = make_spec_doc()
    folder = Folder(repository_id=repo.id, name="Cross-session context", path="cross-session-context")
    db.add(folder)
    db.flush()
    client.set_user(agent_user)
    r = client.post(_url(owner, repo, doc.id), json={"folder_id": str(folder.id)})
    assert r.status_code == 200, r.text
    assert r.json()["folder_id"] == str(folder.id)
    db.refresh(doc)
    assert doc.folder_id == folder.id


def test_move_to_root(client, owner, repo, make_spec_doc, db):
    doc = make_spec_doc()
    folder = Folder(repository_id=repo.id, name="F", path="f")
    db.add(folder)
    db.flush()
    doc.folder_id = folder.id
    db.flush()
    r = client.post(_url(owner, repo, doc.id), json={"folder_id": None})
    assert r.status_code == 200, r.text
    assert r.json()["folder_id"] is None
    db.refresh(doc)
    assert doc.folder_id is None


def test_unknown_folder_404(client, owner, repo, make_spec_doc):
    import uuid
    doc = make_spec_doc()
    r = client.post(_url(owner, repo, doc.id), json={"folder_id": str(uuid.uuid4())})
    assert r.status_code == 404, r.text


def test_unknown_doc_404(client, owner, repo):
    import uuid
    r = client.post(_url(owner, repo, uuid.uuid4()), json={"folder_id": None})
    assert r.status_code == 404, r.text
