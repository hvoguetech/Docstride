"""Tests for POST /repos/{o}/{r}/notes/{id}/promote — promote a Note into a governed
Document (enters agent context) or a tracked Issue (atlas #200).

Covers the acceptance criteria: doc created + linked + retrievable via assemble_context;
issue created + linked; idempotent re-promote; agent may promote but not verify the result;
author-only. Uses the sandboxed ``client``/``db`` fixtures from conftest (nothing persists).
"""

import uuid

from app.models.note import Note
from app.models.document import Document, ContextStatus
from app.models.issue import Issue
from app.services import context_assembly


def _make_note(db, repo, author, *, title=None, body="hello world"):
    note = Note(
        repository_id=repo.id,
        workspace_id=repo.workspace_id,
        author_id=author.id,
        title=title,
        body=body,
        tags=[],
    )
    db.add(note)
    db.flush()
    return note


def _promote(client, owner, repo, note, target):
    return client.post(
        f"/api/v1/repos/{owner.username}/{repo.name}/notes/{note.id}/promote?target={target}"
    )


def test_promote_to_document_creates_active_doc_and_is_retrievable(client, db, repo, owner):
    # A distinctive token so the assemble_context keyword prefilter can find the doc.
    token = f"synapse{uuid.uuid4().hex[:6]}"
    note = _make_note(db, repo, owner, title="Retry backoff finding",
                      body=f"We should {token} the queue when the upstream returns 429.")
    client.set_user(owner)

    resp = _promote(client, owner, repo, note, "document")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["target"] == "document"
    assert data["already_promoted"] is False

    doc_id = data["note"]["doc_id"]
    assert doc_id, "promote must link note.doc_id"
    doc = db.query(Document).filter(Document.id == doc_id).first()
    assert doc is not None
    assert doc.context_status == ContextStatus.active
    assert doc.expires_at is None  # durable — must not TTL out of retrieval

    # AC: the promoted document is retrievable via assemble_context.
    window = context_assembly.assemble(db, repo.id, query=token)
    titles = [i.get("document_title") for i in window["items"]]
    assert doc.title in titles


def test_promote_to_issue_creates_task_and_links(client, db, repo, owner):
    note = _make_note(db, repo, owner, title="Flaky timeout test",
                      body="Investigate the flaky timeout in the worker.")
    client.set_user(owner)

    resp = _promote(client, owner, repo, note, "issue")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["target"] == "issue"
    number = data["note"]["issue_number"]
    assert number

    issue = db.query(Issue).filter(
        Issue.repository_id == repo.id, Issue.number == number
    ).first()
    assert issue is not None
    assert issue.title == "Flaky timeout test"


def test_promote_is_idempotent_per_target(client, db, repo, owner):
    note = _make_note(db, repo, owner, body="idempotent body")
    client.set_user(owner)

    r1 = _promote(client, owner, repo, note, "document")
    r2 = _promote(client, owner, repo, note, "document")
    assert r1.status_code == 200 and r2.status_code == 200, (r1.text, r2.text)
    assert r1.json()["note"]["doc_id"] == r2.json()["note"]["doc_id"]
    assert r2.json()["already_promoted"] is True

    # Exactly one document exists in this (fresh) repo — no duplicate created on re-promote.
    count = db.query(Document).filter(Document.repository_id == repo.id).count()
    assert count == 1


def test_promote_title_fallback_from_body_when_untitled(client, db, repo, owner):
    note = _make_note(db, repo, owner, title=None,
                      body="First line becomes the title\nsecond line is ignored")
    client.set_user(owner)

    resp = _promote(client, owner, repo, note, "issue")
    assert resp.status_code == 200, resp.text
    number = resp.json()["note"]["issue_number"]
    issue = db.query(Issue).filter(
        Issue.repository_id == repo.id, Issue.number == number
    ).first()
    assert issue.title == "First line becomes the title"


def test_agent_may_promote_but_not_verify_resulting_doc(client, db, repo, owner, agent_user):
    # Drafting is execution work — an agent may promote its own note.
    note = _make_note(db, repo, agent_user, title="Agent finding", body="agent promotes this")
    client.set_user(agent_user)

    resp = _promote(client, owner, repo, note, "document")
    assert resp.status_code == 200, resp.text
    doc_id = resp.json()["note"]["doc_id"]
    doc = db.query(Document).filter(Document.id == doc_id).first()
    assert doc.authored_by_type == "agent"
    assert doc.verified_by_human is False  # created as a draft, never auto-verified

    # But a human-only document action (supersede) is refused for an agent — gate unchanged.
    refused = client.post(
        f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc_id}/supersede",
        json={"superseded_id": str(uuid.uuid4())},
    )
    assert refused.status_code == 403


def test_promote_rejects_unknown_target(client, db, repo, owner):
    note = _make_note(db, repo, owner, body="whatever")
    client.set_user(owner)
    resp = _promote(client, owner, repo, note, "bogus")
    assert resp.status_code == 422


def test_cannot_promote_someone_elses_note(client, db, repo, owner, agent_user):
    note = _make_note(db, repo, owner, body="owner's private note")
    client.set_user(agent_user)  # not the author
    resp = _promote(client, owner, repo, note, "document")
    assert resp.status_code == 403
