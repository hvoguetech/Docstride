"""Inbound sync (Linear webhook → atlas) — P3 (#416): the half that makes sync two-way.

parse_webhook is pure and apply_inbound only touches the DB (no network), so these run the
real LinearProvider end-to-end. Focus: field apply, echo suppression, human-gated close, the
loop-break restamp, comments, and the HMAC-verified receiver.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid

import pytest

from app.core.config import settings
from app.models.issue import Comment, Issue, IssueState, IssuePriority
from app.models.issue_event import IssueEvent
from app.models.repository import Repository, RepositoryVisibility
from app.models.sync_integration import IssueSyncLink, ProjectSyncMapping
from app.services.sync import engine, inbound
from app.services.sync.mapping import compute_comment_hash, compute_echo_hash, field_maps_from
from app.services.sync.registry import get_provider

STATUS_MAP = {"open": "s_open", "in_progress": "s_prog", "closed": "s_done"}
_n = {"i": 7000}


@pytest.fixture()
def synced_repo(db, owner, support_ws):
    r = Repository(owner_id=owner.id, name=f"repo_{uuid.uuid4().hex[:8]}",
                   visibility=RepositoryVisibility.PRIVATE, workspace_id=support_ws.id)
    db.add(r)
    db.flush()
    return r


@pytest.fixture()
def mapping(db, synced_repo, support_ws):
    m = ProjectSyncMapping(workspace_id=support_ws.id, repository_id=synced_repo.id,
                           provider="linear", external_project_id="team_1",
                           status_map=STATUS_MAP, enabled=True, auto_close_policy="human_gated")
    db.add(m)
    db.flush()
    return m


def _issue(db, repo, owner, *, title="Orig", body="orig body", status="open"):
    _n["i"] += 1
    issue = Issue(repository_id=repo.id, number=_n["i"], title=title, body=body,
                  author_id=owner.id, state=IssueState.OPEN, status=status,
                  priority=IssuePriority.NORMAL, type="task")
    db.add(issue)
    db.flush()
    return issue


def _link(db, issue, ws, *, external_id="lin1", echo_hash=None):
    link = IssueSyncLink(workspace_id=ws.id, provider="linear", entity_type="issue",
                         entity_id=issue.id, external_id=external_id, echo_hash=echo_hash,
                         origin="atlas", last_direction="outbound")
    db.add(link)
    db.flush()
    return link


def _payload(action="update", ext_id="lin1", **data):
    d = {"id": ext_id}
    d.update(data)
    return {"action": action, "type": "Issue", "data": d}


def _events(db, issue, event_type):
    return (db.query(IssueEvent)
            .filter(IssueEvent.issue_id == issue.id, IssueEvent.event_type == event_type).all())


# ── field apply ────────────────────────────────────────────────────────────────────
def test_inbound_applies_title_and_status(db, synced_repo, owner, support_ws, mapping):
    issue = _issue(db, synced_repo, owner)
    _link(db, issue, support_ws)
    inbound.apply_inbound(db, "linear", _payload(
        title="Edited in Linear", description="new body", state={"id": "s_prog"}))
    db.refresh(issue)
    assert issue.title == "Edited in Linear" and issue.body == "new body"
    assert issue.status == "in_progress" and issue.state == IssueState.OPEN


def test_inbound_echo_is_suppressed(db, synced_repo, owner, support_ws, mapping):
    issue = _issue(db, synced_repo, owner)
    payload = _payload(title="Echoed", description="echo body", state={"id": "s_prog"})
    ev = get_provider("linear").parse_webhook(field_maps_from(mapping), payload)
    _link(db, issue, support_ws, echo_hash=compute_echo_hash(ev.canonical_issue))
    inbound.apply_inbound(db, "linear", payload)
    db.refresh(issue)
    assert issue.title == "Orig"                      # suppressed → NOT applied


def test_no_link_is_ignored(db, synced_repo, owner, support_ws, mapping):
    issue = _issue(db, synced_repo, owner)            # no IssueSyncLink
    inbound.apply_inbound(db, "linear", _payload(ext_id="unknown", title="X"))
    db.refresh(issue)
    assert issue.title == "Orig"


def test_pull_disabled_when_push_only(db, synced_repo, owner, support_ws, mapping):
    mapping.direction = "push"
    db.flush()
    issue = _issue(db, synced_repo, owner)
    _link(db, issue, support_ws)
    inbound.apply_inbound(db, "linear", _payload(title="X", state={"id": "s_prog"}))
    db.refresh(issue)
    assert issue.title == "Orig"


# ── human-gated close ────────────────────────────────────────────────────────────────
def test_human_gated_close_does_not_close(db, synced_repo, owner, support_ws, mapping):
    issue = _issue(db, synced_repo, owner, status="in_progress")
    _link(db, issue, support_ws)
    inbound.apply_inbound(db, "linear", _payload(state={"id": "s_done"}))
    db.refresh(issue)
    assert issue.state == IssueState.OPEN and issue.status == "in_progress"  # NOT closed
    assert len(_events(db, issue, "external_close_suggested")) == 1


def test_auto_close_policy_closes(db, synced_repo, owner, support_ws, mapping):
    mapping.auto_close_policy = "auto"
    db.flush()
    issue = _issue(db, synced_repo, owner, status="in_progress")
    _link(db, issue, support_ws)
    inbound.apply_inbound(db, "linear", _payload(state={"id": "s_done"}))
    db.refresh(issue)
    assert issue.state == IssueState.CLOSED and issue.status == "closed"


def test_ignore_close_policy(db, synced_repo, owner, support_ws, mapping):
    mapping.auto_close_policy = "ignore"
    db.flush()
    issue = _issue(db, synced_repo, owner, status="in_progress")
    _link(db, issue, support_ws)
    inbound.apply_inbound(db, "linear", _payload(state={"id": "s_done"}))
    db.refresh(issue)
    assert issue.state == IssueState.OPEN
    assert _events(db, issue, "external_close_suggested") == []


# ── loop break (restamp) ──────────────────────────────────────────────────────────────
def test_restamp_breaks_outbound_loop(db, synced_repo, owner, support_ws, mapping):
    issue = _issue(db, synced_repo, owner)
    link = _link(db, issue, support_ws)
    inbound.apply_inbound(db, "linear", _payload(title="New", state={"id": "s_prog"}))
    db.refresh(issue)
    db.refresh(link)
    # sync_hash now equals what an outbound push would compute → the triggered push no-ops
    from app.services.sync.mapping import compute_sync_hash
    assert link.sync_hash == compute_sync_hash(engine._canonical_from_issue(issue))
    assert link.origin == "external" and link.last_direction == "inbound"


# ── comments ──────────────────────────────────────────────────────────────────────────
def test_inbound_comment_created(db, synced_repo, owner, support_ws, mapping):
    issue = _issue(db, synced_repo, owner)
    _link(db, issue, support_ws)
    inbound.apply_inbound(db, "linear", {
        "action": "create", "type": "Comment",
        "data": {"id": "cmt1", "body": "hello from linear", "issueId": "lin1",
                 "user": {"email": owner.email}}})
    comments = db.query(Comment).filter(Comment.issue_id == issue.id).all()
    assert len(comments) == 1 and comments[0].body == "hello from linear"
    assert comments[0].author_id == owner.id
    clink = (db.query(IssueSyncLink)
             .filter(IssueSyncLink.entity_type == "comment", IssueSyncLink.external_id == "cmt1")
             .first())
    assert clink is not None


def test_inbound_comment_echo_suppressed(db, synced_repo, owner, support_ws, mapping):
    from app.services.sync.canonical import CanonicalComment, CanonicalUserRef
    issue = _issue(db, synced_repo, owner)
    _link(db, issue, support_ws)
    canonical = CanonicalComment(body="dup", author=CanonicalUserRef(email=owner.email))
    clink = IssueSyncLink(workspace_id=support_ws.id, provider="linear", entity_type="comment",
                          entity_id=uuid.uuid4(), external_id="cmt9",
                          echo_hash=compute_comment_hash(canonical))
    db.add(clink)
    db.flush()
    inbound.apply_inbound(db, "linear", {
        "action": "update", "type": "Comment",
        "data": {"id": "cmt9", "body": "dup", "issueId": "lin1", "user": {"email": owner.email}}})
    # suppressed → no new Comment row created
    assert db.query(Comment).filter(Comment.issue_id == issue.id).count() == 0


# ── parse_webhook (pure) ──────────────────────────────────────────────────────────────
def test_parse_issue_maps_status(mapping):
    ev = get_provider("linear").parse_webhook(field_maps_from(mapping), _payload(
        title="T", state={"id": "s_done"}))
    assert ev.entity_type == "issue" and ev.external_id == "lin1"
    assert ev.canonical_issue.status == "closed"      # reverse-mapped


def test_parse_unmapped_status_is_empty(mapping):
    ev = get_provider("linear").parse_webhook(field_maps_from(mapping), _payload(
        title="T", state={"id": "s_unknown"}))
    assert ev.canonical_issue.status == ""            # engine will skip it (no clobber)


def test_parse_unknown_type_is_none(mapping):
    assert get_provider("linear").parse_webhook(
        field_maps_from(mapping), {"action": "update", "type": "Project", "data": {"id": "p1"}}) is None


# ── webhook receiver (HMAC) ───────────────────────────────────────────────────────────
def _sig(secret, body):
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def test_webhook_rejects_bad_signature(client, monkeypatch):
    monkeypatch.setattr(settings, "LINEAR_WEBHOOK_SECRET", "whsec", raising=False)
    r = client.post("/api/v1/linear/webhooks", content=b"{}",
                    headers={"linear-signature": "deadbeef"})
    assert r.status_code == 401


def test_webhook_disabled_acks_and_ignores(client, monkeypatch):
    monkeypatch.setattr(settings, "LINEAR_WEBHOOK_SECRET", "whsec", raising=False)
    monkeypatch.setattr(settings, "EXTERNAL_TRACKER_SYNC_ENABLED", False, raising=False)
    body = b'{"action":"update","type":"Issue","data":{"id":"x"}}'
    r = client.post("/api/v1/linear/webhooks", content=body,
                    headers={"linear-signature": _sig("whsec", body)})
    assert r.status_code == 200 and r.json().get("ignored") == "sync disabled"


def test_webhook_enabled_dispatches(client, monkeypatch):
    monkeypatch.setattr(settings, "LINEAR_WEBHOOK_SECRET", "whsec", raising=False)
    monkeypatch.setattr(settings, "EXTERNAL_TRACKER_SYNC_ENABLED", True, raising=False)
    import app.api.linear as linear_api_mod
    calls = []
    monkeypatch.setattr(linear_api_mod.dispatch, "apply_inbound",
                        lambda provider, payload: calls.append((provider, payload)))
    body = b'{"action":"update","type":"Issue","data":{"id":"lin1"}}'
    r = client.post("/api/v1/linear/webhooks", content=body,
                    headers={"linear-signature": _sig("whsec", body)})
    assert r.status_code == 200 and len(calls) == 1 and calls[0][0] == "linear"
