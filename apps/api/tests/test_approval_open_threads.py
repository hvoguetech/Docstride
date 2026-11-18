"""Approval waits only for the comment threads the Comments panel shows as open.

Bug: a document with every thread resolved could not be approved ("2 unresolved comment(s)") because
the check also counted replies (only a thread's first comment is ever resolved) and threads left on
older versions (hidden in the panel, so nobody can resolve them). Both approval paths — moving the
stage to Approved and the spec /approve action — now count open threads on the current version.
"""
from __future__ import annotations

import pytest

from app.models.document import DocumentComment, DocumentRevision


@pytest.fixture(autouse=True)
def _repo_member_access(monkeypatch):
    monkeypatch.setattr("app.core.doc_access.ensure_repo_access", lambda *a, **k: None)


@pytest.fixture
def ws_repo(db, repo, support_ws):
    repo.workspace_id = support_ws.id
    db.flush()
    return repo


def _stage(client, owner, repo, doc, key="approved"):
    return client.put(f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/stage", json={"stage_key": key})


def _comment(db, doc, owner, *, resolved=False, parent=None, rev=1):
    c = DocumentComment(document_id=doc.id, author_id=owner.id, body="x", resolved=resolved,
                        parent_comment_id=parent.id if parent else None, revision_number=rev)
    db.add(c)
    db.flush()
    return c


def _bump(db, doc, number):
    rev = DocumentRevision(document_id=doc.id, revision_number=number, editor_id=doc.author_id, title=doc.title,
                           content_json={"type": "doc", "content": []}, content_html="", content_text=f"v{number}")
    db.add(rev)
    db.flush()
    doc.current_revision_id = rev.id
    db.flush()


def test_resolved_threads_with_replies_do_not_block(client, owner, ws_repo, make_spec_doc, db):
    doc = make_spec_doc(readiness="in_review")
    for _ in range(2):                                   # the reported case: 2 resolved threads, each replied to
        top = _comment(db, doc, owner, resolved=True)
        _comment(db, doc, owner, parent=top)            # replies are never marked resolved themselves
    r = _stage(client, owner, ws_repo, doc)
    assert r.status_code == 200, r.text
    db.refresh(doc)
    assert doc.readiness == "agent_ready"


def test_open_thread_on_this_version_blocks(client, owner, ws_repo, make_spec_doc, db):
    doc = make_spec_doc(readiness="in_review")
    top = _comment(db, doc, owner)
    _comment(db, doc, owner, parent=top)                 # its reply doesn't count twice
    r = _stage(client, owner, ws_repo, doc)
    assert r.status_code == 409 and r.json()["detail"].startswith("1 open comment thread")
    db.refresh(doc)
    assert doc.readiness == "in_review"


def test_open_thread_on_an_older_version_does_not_block(client, owner, ws_repo, make_spec_doc, db):
    doc = make_spec_doc(readiness="in_review")
    _comment(db, doc, owner, rev=1)                      # left open on v1
    _bump(db, doc, 2)                                    # the document is now on v2
    assert _stage(client, owner, ws_repo, doc).status_code == 200


def test_thread_without_a_version_still_blocks(client, owner, ws_repo, make_spec_doc, db):
    doc = make_spec_doc(readiness="in_review")
    _comment(db, doc, owner, rev=None)                   # older data: no version recorded
    assert _stage(client, owner, ws_repo, doc).status_code == 409


def test_count_helper_matches_the_panel(db, owner, make_spec_doc):
    from app.services.comment_threads import open_thread_count
    doc = make_spec_doc()
    a = _comment(db, doc, owner)                          # open, counts
    _comment(db, doc, owner, parent=a)                    # reply, ignored
    _comment(db, doc, owner, resolved=True)               # resolved, ignored
    _comment(db, doc, owner, rev=None)                    # unversioned open, counts
    _comment(db, doc, owner, rev=7)                       # another version, ignored
    assert open_thread_count(db, doc) == 2
