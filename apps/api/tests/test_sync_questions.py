"""Open-question ↔ tracker round-trip (atlas #695 plugin slice).

Outbound: an open SpecQuestion → a tracker issue (+ IssueSyncLink). Inbound: a comment or a
close on that linked issue records the answer on the question, attributed to the external actor.
Uses the in-memory FakeProvider from test_sync_engine (no network)."""

from __future__ import annotations

import pytest

from app.models.document import SpecQuestion
from app.models.sync_integration import IssueSyncLink, ProjectSyncMapping
from app.services.sync import question_sync
from app.services.sync.canonical import CanonicalComment, CanonicalUserRef
from app.services.sync.provider import WebhookEvent

from tests.test_sync_engine import FakeProvider


@pytest.fixture()
def mapping(db, support_ws, repo):
    m = ProjectSyncMapping(
        workspace_id=support_ws.id, repository_id=repo.id, provider="linear",
        external_project_id="team_1", external_project_name="Engineering",
    )
    db.add(m)
    db.flush()
    return m


@pytest.fixture()
def question(db, make_spec_doc):
    doc = make_spec_doc()
    q = SpecQuestion(document_id=doc.id, ref="Q-1", question="Which auth provider do we use?",
                     options=["Auth0", "Cognito"], status="open", classification="needs_decision")
    db.add(q)
    db.flush()
    return q


def _link(db, q):
    return (db.query(IssueSyncLink)
            .filter(IssueSyncLink.provider == "linear",
                    IssueSyncLink.entity_type == "spec_question",
                    IssueSyncLink.entity_id == q.id).first())


# ── outbound ────────────────────────────────────────────────────────────────────────────
def test_push_question_creates_issue_and_link(db, mapping, question):
    fake = FakeProvider()
    result = question_sync.push_question(db, question.id, "linear", _provider=fake, _conn=None)

    assert result["status"] == "created"
    assert len(fake.created) == 1
    assert "Q-1" in fake.created[0].title       # ref carried into the tracker title
    link = _link(db, question)
    assert link is not None and link.external_id == result["external_id"]
    assert link.entity_type == "spec_question" and link.origin == "atlas"


def test_push_question_skips_when_not_open(db, mapping, question):
    question.status = "answered"
    db.flush()
    result = question_sync.push_question(db, question.id, "linear", _provider=FakeProvider(), _conn=None)
    assert result["status"] == "skipped" and result["reason"] == "not_open"


def test_push_question_skips_without_mapping(db, question):
    result = question_sync.push_question(db, question.id, "linear", _provider=FakeProvider(), _conn=None)
    assert result["status"] == "skipped" and result["reason"] == "no_mapping"


def test_push_question_is_idempotent(db, mapping, question):
    fake = FakeProvider()
    question_sync.push_question(db, question.id, "linear", _provider=fake, _conn=None)
    result = question_sync.push_question(db, question.id, "linear", _provider=fake, _conn=None)
    assert result["status"] == "exists"
    assert len(fake.created) == 1               # not filed twice


# ── inbound ─────────────────────────────────────────────────────────────────────────────
def _comment_event(link, body, email="jane@corp.io", name="Jane – Legal"):
    return WebhookEvent(
        action="created", entity_type="comment", external_id="cmt_1",
        external_issue_id=link.external_id,
        canonical_comment=CanonicalComment(
            body=body, author=CanonicalUserRef(email=email, display_name=name, external_id="U9")),
    )


def test_inbound_comment_records_attributed_answer(db, mapping, question):
    fake = FakeProvider()
    question_sync.push_question(db, question.id, "linear", _provider=fake, _conn=None)
    link = _link(db, question)

    result = question_sync.handle_webhook(db, "linear", _comment_event(link, "Use Auth0."))
    assert result["status"] == "answered"
    db.refresh(question)
    assert question.status == "answered"
    assert question.answer == "Use Auth0."
    assert question.answered_by_external["source"] == "linear"
    assert question.answered_by_external["label"] == "Jane – Legal"
    assert question.classification == "known"


def test_inbound_close_resolves_question(db, mapping, question):
    fake = FakeProvider()
    question_sync.push_question(db, question.id, "linear", _provider=fake, _conn=None)
    link = _link(db, question)

    ev = WebhookEvent(action="updated", entity_type="issue", external_id=link.external_id,
                      raw={"data": {"state": {"type": "completed"}}})
    result = question_sync.handle_webhook(db, "linear", ev)
    assert result["status"] == "resolved"
    db.refresh(question)
    assert question.status == "answered"


def test_inbound_issue_update_not_close_is_ignored(db, mapping, question):
    fake = FakeProvider()
    question_sync.push_question(db, question.id, "linear", _provider=fake, _conn=None)
    link = _link(db, question)
    ev = WebhookEvent(action="updated", entity_type="issue", external_id=link.external_id,
                      raw={"data": {"state": {"type": "started"}}})
    result = question_sync.handle_webhook(db, "linear", ev)
    assert result["status"] == "ignored" and result["reason"] == "not_a_close"


def test_handle_webhook_returns_none_for_unlinked_issue(db):
    """A plain issue event with no question link falls through (None) to the issue engine."""
    ev = WebhookEvent(action="updated", entity_type="issue", external_id="iss_unknown",
                      raw={"data": {"state": {"type": "completed"}}})
    assert question_sync.handle_webhook(db, "linear", ev) is None
