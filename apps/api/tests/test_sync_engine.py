"""External-tracker sync ENGINE — P2/P3 wiring (atlas #412).

Exercises the DB-aware engine end-to-end with an in-memory fake provider (no network):
outbound create/update/no-op, echo suppression, inbound apply, direction + auto-close policy.
"""

from __future__ import annotations

import pytest

from app.models.issue import IssuePriority, IssueState
from app.models.sync_integration import IssueSyncLink, ProjectSyncMapping
from app.services.sync import engine
from app.services.sync.canonical import CanonicalIssue
from app.services.sync.mapping import compute_sync_hash
from app.services.sync.provider import ExternalRef, SyncProvider, WebhookEvent

STATUS_MAP = {"open": "state_backlog", "in_progress": "state_started", "closed": "state_done"}
PRIORITY_MAP = {"low": "4", "normal": "3", "high": "2", "critical": "1"}


class FakeProvider(SyncProvider):
    """Records outbound calls; needs no network. Enough to drive the engine."""
    provider_key = "linear"

    def __init__(self):
        self.created: list = []
        self.updated: list = []
        self._seq = 0

    def list_projects(self, conn):
        return []

    def list_states(self, conn, external_project_id):
        return []

    def fetch_issue(self, conn, maps, external_id):
        raise NotImplementedError

    def create_issue(self, conn, maps, external_project_id, issue):
        self._seq += 1
        self.created.append(issue)
        return ExternalRef(external_id=f"iss_{self._seq}", external_key=f"ENG-{self._seq}",
                           external_url=f"https://linear.app/issue/iss_{self._seq}")

    def update_issue(self, conn, maps, external_id, issue):
        self.updated.append((external_id, issue))
        return ExternalRef(external_id=external_id)

    def create_comment(self, conn, external_issue_id, comment):
        return ExternalRef(external_id="cmt_1")

    def update_comment(self, conn, external_comment_id, comment):
        return ExternalRef(external_id=external_comment_id)

    def verify_webhook(self, headers, raw_body, secret):
        return True

    def parse_webhook(self, maps, payload):
        return None


@pytest.fixture()
def mapping(db, support_ws, repo):
    m = ProjectSyncMapping(
        workspace_id=support_ws.id, repository_id=repo.id, provider="linear",
        external_project_id="team_1", external_project_name="Engineering",
        status_map=STATUS_MAP, priority_map=PRIORITY_MAP,
    )
    db.add(m)
    db.flush()
    return m


def _push(db, issue, fake):
    return engine.push_issue(db, issue.id, "linear", _provider=fake, _conn=None)


def _link(db, issue):
    return (db.query(IssueSyncLink)
            .filter(IssueSyncLink.provider == "linear",
                    IssueSyncLink.entity_type == "issue",
                    IssueSyncLink.entity_id == issue.id).first())


# ── outbound ──────────────────────────────────────────────────────────────────────────
def test_push_creates_link_and_stamps_hash(db, mapping, make_issue):
    issue = make_issue()
    fake = FakeProvider()
    result = _push(db, issue, fake)

    assert result["status"] == "created"
    assert len(fake.created) == 1
    link = _link(db, issue)
    assert link is not None
    assert link.external_key == result["external_key"]
    assert link.origin == "atlas" and link.last_direction == "outbound"
    assert link.sync_hash == compute_sync_hash(engine.canonical_from_issue(issue))


def test_push_unchanged_is_noop(db, mapping, make_issue):
    issue = make_issue()
    fake = FakeProvider()
    _push(db, issue, fake)
    result = _push(db, issue, fake)              # nothing changed since last push
    assert result["status"] == "unchanged"
    assert fake.updated == []                    # no second external write


def test_push_after_change_updates(db, mapping, make_issue):
    issue = make_issue()
    fake = FakeProvider()
    _push(db, issue, fake)
    issue.title = "A different title"
    db.flush()
    result = _push(db, issue, fake)
    assert result["status"] == "updated"
    assert len(fake.updated) == 1
    assert _link(db, issue).sync_hash == compute_sync_hash(engine.canonical_from_issue(issue))


def test_push_skips_without_mapping(db, make_issue):
    issue = make_issue()                          # no ProjectSyncMapping for this repo
    result = _push(db, issue, FakeProvider())
    assert result["status"] == "skipped" and result["reason"] == "no_mapping"


def test_push_skips_when_direction_pull(db, mapping, make_issue):
    mapping.direction = "pull"
    db.flush()
    result = _push(db, make_issue(), FakeProvider())
    assert result["status"] == "skipped" and result["reason"] == "direction_pull"


def test_push_skips_when_disabled(db, mapping, make_issue):
    mapping.enabled = False
    db.flush()
    result = _push(db, make_issue(), FakeProvider())
    assert result["status"] == "skipped" and result["reason"] == "no_mapping"


# ── inbound + echo suppression ──────────────────────────────────────────────────────────
def _event(issue, **overrides) -> WebhookEvent:
    canonical = engine.canonical_from_issue(issue)
    for k, v in overrides.items():
        setattr(canonical, k, v)
    canonical.external_id = "iss_1"
    return WebhookEvent(action="updated", entity_type="issue",
                        external_id="iss_1", canonical_issue=canonical)


def test_echo_of_our_own_write_is_suppressed(db, mapping, make_issue):
    issue = make_issue()
    fake = FakeProvider()
    _push(db, issue, fake)                        # stamps link.sync_hash with what we sent
    before = issue.title

    # the provider echoes our exact write back as a webhook
    result = engine.apply_webhook_event(db, mapping.workspace_id, "linear", _event(issue))
    assert result["status"] == "echo_suppressed"
    assert issue.title == before                  # nothing applied


def test_external_change_is_applied(db, mapping, make_issue):
    issue = make_issue()
    fake = FakeProvider()
    _push(db, issue, fake)

    ev = _event(issue, title="Edited in Linear", status="in_progress")
    result = engine.apply_webhook_event(db, mapping.workspace_id, "linear", ev)
    assert result["status"] == "applied"
    db.refresh(issue)
    assert issue.title == "Edited in Linear"
    assert issue.status == "in_progress"
    link = _link(db, issue)
    assert link.origin == "external" and link.last_direction == "inbound"
    assert link.sync_hash == compute_sync_hash(ev.canonical_issue)


def test_inbound_priority_applied(db, mapping, make_issue):
    issue = make_issue()
    _push(db, issue, FakeProvider())
    engine.apply_webhook_event(db, mapping.workspace_id, "linear", _event(issue, priority="critical"))
    db.refresh(issue)
    assert issue.priority == IssuePriority.CRITICAL


def test_inbound_without_link_is_ignored(db, mapping, make_issue):
    # never pushed → no IssueSyncLink → an inbound update has nothing to attach to
    result = engine.apply_webhook_event(db, mapping.workspace_id, "linear", _event(make_issue()))
    assert result["status"] == "ignored" and result["reason"] == "no_link"


# ── auto-close policy ───────────────────────────────────────────────────────────────────
def test_human_gated_blocks_external_close(db, mapping, make_issue):
    mapping.auto_close_policy = "human_gated"
    db.flush()
    issue = make_issue()
    _push(db, issue, FakeProvider())
    engine.apply_webhook_event(db, mapping.workspace_id, "linear", _event(issue, status="closed"))
    db.refresh(issue)
    assert issue.status != "closed"              # a human must close in atlas
    assert issue.state == IssueState.OPEN


def test_auto_policy_applies_external_close(db, mapping, make_issue):
    mapping.auto_close_policy = "auto"
    db.flush()
    issue = make_issue()
    _push(db, issue, FakeProvider())
    result = engine.apply_webhook_event(db, mapping.workspace_id, "linear",
                                        _event(issue, status="closed"))
    assert result["status"] == "applied"
    db.refresh(issue)
    assert issue.status == "closed"
    assert issue.state == IssueState.CLOSED
