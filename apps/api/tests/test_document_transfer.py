"""Spec ownership transfer — reassign a document's author (atlas #160).

author_id is set once at creation and gates nothing (access is role-based); this is
the sole reassignment path, and it unblocks offboarding (author_id is a RESTRICT FK).
Workspace-role resolution is monkeypatched so these tests exercise OUR gate/validation
logic, not Casbin.
"""

import pytest

from app.core import access
from app.api import documents as docs_api


def _url(owner, repo, doc_id):
    return f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc_id}/transfer"


@pytest.fixture()
def in_workspace(db, repo, support_ws):
    """Put the repo in a workspace so target membership is resolvable via roles."""
    repo.workspace_id = support_ws.id
    db.flush()
    return support_ws


def _roles_for(target_username, roles):
    """A get_user_roles stand-in: `roles` for target_username, [] for everyone else."""
    return lambda username, slug: list(roles) if username == target_username else []


def test_transfer_reassigns_author(client, db, owner, repo, make_user, make_spec_doc, in_workspace, monkeypatch):
    target = make_user()
    monkeypatch.setattr(access, "get_user_roles", _roles_for(target.username, ["admin"]))
    doc = make_spec_doc()  # authored by `owner`
    assert doc.author_id == owner.id

    resp = client.post(_url(owner, repo, doc.id), json={"new_author": target.username})
    assert resp.status_code == 200, resp.text
    assert resp.json()["author_id"] == str(target.id)
    db.refresh(doc)
    assert doc.author_id == target.id


def test_transfer_accepts_user_id(client, db, owner, repo, make_user, make_spec_doc, in_workspace, monkeypatch):
    target = make_user()
    monkeypatch.setattr(access, "get_user_roles", _roles_for(target.username, ["admin"]))
    doc = make_spec_doc()
    resp = client.post(_url(owner, repo, doc.id), json={"new_author": str(target.id)})
    assert resp.status_code == 200, resp.text
    db.refresh(doc)
    assert doc.author_id == target.id


def test_transfer_unknown_user_404(client, db, owner, repo, make_spec_doc, in_workspace):
    doc = make_spec_doc()
    resp = client.post(_url(owner, repo, doc.id), json={"new_author": "nobody-here"})
    assert resp.status_code == 404


def test_transfer_non_member_rejected_422(client, db, owner, repo, make_user, make_spec_doc, in_workspace, monkeypatch):
    outsider = make_user()  # no role in the workspace
    monkeypatch.setattr(access, "get_user_roles", lambda u, s: [])
    # The client fixture neuters ensure_repo_access to a no-op; restore the real check
    # here so the membership validation is actually exercised.
    monkeypatch.setattr(docs_api, "ensure_repo_access", access.ensure_repo_access)
    doc = make_spec_doc()
    resp = client.post(_url(owner, repo, doc.id), json={"new_author": outsider.username})
    assert resp.status_code == 422
    assert "member" in resp.json()["detail"].lower()


def test_transfer_to_current_owner_422(client, db, owner, repo, make_spec_doc, in_workspace):
    """Already owned by the target → no-op rejected (owner passes access via owner_id)."""
    doc = make_spec_doc()
    resp = client.post(_url(owner, repo, doc.id), json={"new_author": owner.username})
    assert resp.status_code == 422
    assert "already owned" in resp.json()["detail"].lower()


def test_transfer_repoints_dangling_lock(client, db, owner, repo, make_user, make_spec_doc, in_workspace, monkeypatch):
    target = make_user()
    monkeypatch.setattr(access, "get_user_roles", _roles_for(target.username, ["admin"]))
    doc = make_spec_doc()
    doc.is_locked = True
    doc.locked_by_id = owner.id
    db.flush()

    resp = client.post(_url(owner, repo, doc.id), json={"new_author": target.username})
    assert resp.status_code == 200, resp.text
    db.refresh(doc)
    assert doc.author_id == target.id
    assert doc.locked_by_id == target.id  # lock handed to the new owner


def test_transfer_forbidden_for_non_admin_caller(client, db, owner, repo, make_user, make_spec_doc, in_workspace, monkeypatch):
    """A caller who is neither the repo owner nor a workspace owner/admin gets 403."""
    stranger = make_user()
    target = make_user()
    doc = make_spec_doc()
    # Caller gate reads get_user_roles from the documents module namespace.
    monkeypatch.setattr(docs_api, "get_user_roles", lambda u, s: [])
    client.set_user(stranger)  # authenticate as a non-owner, non-admin
    resp = client.post(_url(owner, repo, doc.id), json={"new_author": target.username})
    assert resp.status_code == 403


def test_transfer_logs_activity(client, db, owner, repo, make_user, make_spec_doc, in_workspace, monkeypatch):
    from app.models.issue_event import IssueEvent
    target = make_user()
    monkeypatch.setattr(access, "get_user_roles", _roles_for(target.username, ["admin"]))
    doc = make_spec_doc()
    client.post(_url(owner, repo, doc.id), json={"new_author": target.username})
    ev = (db.query(IssueEvent)
          .filter(IssueEvent.event_type == "document_ownership_transferred",
                  IssueEvent.repository_id == repo.id)
          .first())
    assert ev is not None and ev.payload.get("new_value") == str(target.id)
