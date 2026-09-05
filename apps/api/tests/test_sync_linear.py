"""LinearProvider pure-logic tests (atlas #412) — webhook verify/route/parse + native→canonical.

No network: only the HMAC signature check and the payload-mapping paths are exercised (the
GraphQL methods need a live Linear org and are covered by manual/integration testing)."""

from __future__ import annotations

import hmac
import json
from hashlib import sha256

from app.services.sync.linear import LinearProvider
from app.services.sync.mapping import field_maps_from

STATUS_MAP = {"open": "state_backlog", "in_progress": "state_started", "closed": "state_done"}
PRIORITY_MAP = {"low": "4", "normal": "3", "high": "2", "critical": "1"}


def _maps():
    class _M:
        status_map = STATUS_MAP
        priority_map = PRIORITY_MAP
        label_map = None
    return field_maps_from(_M())


def _issue_payload(**data):
    base = {
        "id": "iss_abc", "identifier": "ENG-9", "url": "https://linear.app/issue/iss_abc",
        "title": "Broken thing", "description": "details", "priority": 2,
        "state": {"id": "state_started", "name": "In Progress", "type": "started"},
        "team": {"id": "team_1"},
    }
    base.update(data)
    return {"action": "update", "type": "Issue", "organizationId": "org_1", "data": base}


# ── signature verification ──────────────────────────────────────────────────────────────
def test_verify_webhook_accepts_valid_signature():
    p = LinearProvider()
    raw = b'{"hello":"world"}'
    secret = "s3cret"
    sig = hmac.new(secret.encode(), raw, sha256).hexdigest()
    assert p.verify_webhook({"linear-signature": sig}, raw, secret) is True


def test_verify_webhook_rejects_bad_signature_and_empty_secret():
    p = LinearProvider()
    raw = b'{"hello":"world"}'
    assert p.verify_webhook({"linear-signature": "deadbeef"}, raw, "s3cret") is False
    assert p.verify_webhook({}, raw, "s3cret") is False
    assert p.verify_webhook({"linear-signature": "x"}, raw, "") is False


# ── routing (map-free identity extraction) ──────────────────────────────────────────────
def test_route_webhook_extracts_identity():
    r = LinearProvider().route_webhook(_issue_payload())
    assert r is not None
    assert r.org_id == "org_1"
    assert r.external_project_id == "team_1"
    assert r.external_id == "iss_abc"
    assert r.entity_type == "issue"
    assert r.action == "updated"


def test_route_webhook_ignores_unknown_type():
    assert LinearProvider().route_webhook({"type": "Project", "data": {"id": "p1"}}) is None


# ── parse (native → canonical, maps applied) ────────────────────────────────────────────
def test_parse_issue_maps_status_and_priority():
    ev = LinearProvider().parse_webhook(_maps(), _issue_payload())
    assert ev is not None and ev.entity_type == "issue"
    ci = ev.canonical_issue
    assert ci.title == "Broken thing"
    assert ci.status == "in_progress"      # state_started -> in_progress (reverse map)
    assert ci.priority == "high"           # 2 -> "2" -> high (reverse map)
    assert ci.external_key == "ENG-9"


def test_parse_issue_close_maps_to_closed():
    payload = _issue_payload(state={"id": "state_done", "name": "Done", "type": "completed"})
    ev = LinearProvider().parse_webhook(_maps(), payload)
    assert ev.canonical_issue.status == "closed"


def test_parse_comment_event():
    payload = {
        "action": "create", "type": "Comment", "organizationId": "org_1",
        "data": {"id": "cmt_1", "body": "a note", "url": "https://linear.app/c/1",
                 "user": {"email": "a@x.io", "name": "A"}, "issue": {"id": "iss_abc"}},
    }
    ev = LinearProvider().parse_webhook(_maps(), payload)
    assert ev is not None and ev.entity_type == "comment"
    assert ev.canonical_comment.body == "a note"
    assert ev.canonical_comment.author.email == "a@x.io"
    assert ev.external_issue_id == "iss_abc"


def test_parse_drops_payload_without_id():
    assert LinearProvider().parse_webhook(_maps(), {"type": "Issue", "data": {}}) is None
