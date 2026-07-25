"""External-tracker sync foundation — P0 (#413).

Pure primitives (mapping, sync_hash, echo suppression, the SyncProvider port) plus a
model round-trip against the real schema. The FakeProvider exercises the full
push → webhook-echo cycle end-to-end without any network, which is the load-bearing
proof that the echo guard actually suppresses our own writes.
"""

from __future__ import annotations

import pytest
from sqlalchemy.exc import IntegrityError

from app.services.sync.canonical import CanonicalComment, CanonicalIssue, CanonicalUserRef
from app.services.sync.mapping import (
    FieldMaps,
    compute_comment_hash,
    compute_sync_hash,
    field_maps_from,
    is_echo,
    map_labels_in,
    map_labels_out,
    map_priority_in,
    map_priority_out,
    map_status_in,
    map_status_out,
)
from app.services.sync.provider import ExternalRef, SyncProvider, WebhookEvent
from app.models.sync_integration import IssueSyncLink, ProjectSyncMapping


# ── a bijective mapping like a real ProjectSyncMapping row would carry ──────────────
STATUS_MAP = {"open": "state_backlog", "in_progress": "state_started", "closed": "state_done"}
PRIORITY_MAP = {"low": "4", "normal": "3", "high": "2", "critical": "1"}
LABEL_MAP = {"bug": "Bug"}  # only the exception is mapped; other labels pass through


def _maps() -> FieldMaps:
    class _M:
        status_map = STATUS_MAP
        priority_map = PRIORITY_MAP
        label_map = LABEL_MAP
    return field_maps_from(_M())


def _issue(**kw) -> CanonicalIssue:
    base = dict(
        title="Fix the thing",
        body="It is broken.",
        status="in_progress",
        priority="high",
        type="bug",
        assignees=[CanonicalUserRef(email="a@x.io"), CanonicalUserRef(email="b@x.io")],
        labels=["bug", "backend"],
    )
    base.update(kw)
    return CanonicalIssue(**base)


# ── mapping ─────────────────────────────────────────────────────────────────────────
def test_status_map_round_trips_both_directions():
    maps = _maps()
    for atlas, external in STATUS_MAP.items():
        assert map_status_out(atlas, maps) == external
        assert map_status_in(external, maps) == atlas


def test_priority_map_round_trips():
    maps = _maps()
    assert map_priority_out("critical", maps) == "1"
    assert map_priority_in("1", maps) == "critical"


def test_unmapped_status_returns_none_not_identity():
    maps = _maps()
    assert map_status_out("blocked", maps) is None       # 'blocked' isn't in STATUS_MAP
    assert map_status_in("state_unknown", maps) is None


def test_labels_identity_fallback_and_override():
    maps = _maps()
    # 'bug' is overridden, 'backend' passes through unchanged.
    assert map_labels_out(["bug", "backend"], maps) == ["Bug", "backend"]
    assert map_labels_in(["Bug", "backend"], maps) == ["bug", "backend"]


def test_reverse_map_collision_is_deterministic():
    # Two atlas values collapse to one external value; reverse keeps the first sorted key.
    class _M:
        status_map = {"open": "todo", "in_progress": "todo", "closed": "done"}
        priority_map = None
        label_map = None
    maps = field_maps_from(_M())
    assert map_status_in("todo", maps) == "in_progress"  # 'in_progress' < 'open' sorted
    assert map_status_in("done", maps) == "closed"


def test_field_maps_from_none_is_empty():
    maps = field_maps_from(None)
    assert map_status_out("open", maps) is None
    assert map_labels_out(["x"], maps) == ["x"]          # identity fallback still holds


# ── sync_hash / echo ─────────────────────────────────────────────────────────────────
def test_sync_hash_is_deterministic():
    assert compute_sync_hash(_issue()) == compute_sync_hash(_issue())


def test_sync_hash_ignores_assignee_and_label_order():
    a = _issue(
        assignees=[CanonicalUserRef(email="a@x.io"), CanonicalUserRef(email="b@x.io")],
        labels=["bug", "backend"],
    )
    b = _issue(
        assignees=[CanonicalUserRef(email="B@x.io"), CanonicalUserRef(email="a@x.io")],
        labels=["backend", "bug"],
    )
    assert compute_sync_hash(a) == compute_sync_hash(b)  # order + case insensitive on email


def test_sync_hash_ignores_external_identity_fields():
    a = _issue()
    b = _issue(external_id="LIN-1", external_key="ENG-1", external_url="http://x")
    assert compute_sync_hash(a) == compute_sync_hash(b)


def test_sync_hash_changes_on_content_change():
    assert compute_sync_hash(_issue()) != compute_sync_hash(_issue(title="Different"))
    assert compute_sync_hash(_issue()) != compute_sync_hash(_issue(status="closed"))
    assert compute_sync_hash(_issue()) != compute_sync_hash(_issue(labels=["bug"]))


def test_is_echo_matches_only_identical_content():
    stored = compute_sync_hash(_issue())
    assert is_echo(_issue(), stored) is True
    assert is_echo(_issue(title="Changed"), stored) is False
    assert is_echo(_issue(), None) is False              # never an echo without a stored hash


def test_comment_hash_deterministic_and_content_sensitive():
    c1 = CanonicalComment(body="hello", author=CanonicalUserRef(email="a@x.io"))
    c2 = CanonicalComment(body="hello", author=CanonicalUserRef(email="A@x.io"))
    c3 = CanonicalComment(body="different", author=CanonicalUserRef(email="a@x.io"))
    assert compute_comment_hash(c1) == compute_comment_hash(c2)
    assert compute_comment_hash(c1) != compute_comment_hash(c3)


# ── the SyncProvider port, exercised end-to-end via an in-memory fake ─────────────────
class FakeProvider(SyncProvider):
    """An in-memory Linear-ish provider: stores native issues in a dict and maps
    native↔canonical through the FieldMaps, so a real push→echo cycle can be simulated."""

    provider_key = "linear"

    def __init__(self):
        self._issues: dict[str, dict] = {}
        self._comments: dict[str, dict] = {}
        self._seq = 0

    def _native(self, maps, issue: CanonicalIssue) -> dict:
        return {
            "title": issue.title,
            "description": issue.body,
            "type": issue.type,
            "state_id": map_status_out(issue.status, maps),
            "priority_id": map_priority_out(issue.priority, maps),
            "assignee_emails": sorted(a.email for a in issue.assignees if a and a.email),
            "label_names": map_labels_out(issue.labels, maps),
        }

    def _to_canonical(self, maps, ext_id: str, native: dict) -> CanonicalIssue:
        return CanonicalIssue(
            title=native["title"],
            body=native["description"],
            type=native["type"],
            status=map_status_in(native["state_id"], maps) or "open",
            priority=map_priority_in(native["priority_id"], maps) or "normal",
            assignees=[CanonicalUserRef(email=e) for e in native["assignee_emails"]],
            labels=map_labels_in(native["label_names"], maps),
            external_id=ext_id,
            external_key=f"ENG-{ext_id.split('_')[-1]}",
            external_url=f"https://linear.app/issue/{ext_id}",
        )

    def list_projects(self, conn):  # pragma: no cover - trivial
        return []

    def list_states(self, conn, external_project_id):  # pragma: no cover - trivial
        return []

    def fetch_issue(self, conn, maps, external_id):
        return self._to_canonical(maps, external_id, self._issues[external_id])

    def create_issue(self, conn, maps, external_project_id, issue):
        self._seq += 1
        ext_id = f"iss_{self._seq}"
        self._issues[ext_id] = self._native(maps, issue)
        return ExternalRef(external_id=ext_id, external_key=f"ENG-{self._seq}",
                           external_url=f"https://linear.app/issue/{ext_id}")

    def update_issue(self, conn, maps, external_id, issue):
        self._issues[external_id] = self._native(maps, issue)
        return ExternalRef(external_id=external_id)

    def create_comment(self, conn, external_issue_id, comment):
        self._seq += 1
        ext_id = f"cmt_{self._seq}"
        self._comments[ext_id] = {"body": comment.body, "issue": external_issue_id}
        return ExternalRef(external_id=ext_id)

    def update_comment(self, conn, external_comment_id, comment):  # pragma: no cover
        self._comments[external_comment_id]["body"] = comment.body
        return ExternalRef(external_id=external_comment_id)

    def verify_webhook(self, headers, raw_body, secret):  # pragma: no cover - P1 concern
        return True

    def parse_webhook(self, maps, payload):
        ext_id = payload["external_id"]
        return WebhookEvent(
            action=payload["action"],
            entity_type="issue",
            external_id=ext_id,
            canonical_issue=self._to_canonical(maps, ext_id, self._issues[ext_id]),
        )


def test_incomplete_provider_cannot_instantiate():
    class Partial(SyncProvider):
        provider_key = "linear"
        # deliberately implements nothing
    with pytest.raises(TypeError):
        Partial()  # ABC with unimplemented abstract methods


def test_push_then_webhook_is_suppressed_as_echo():
    """The core guarantee: our own write, echoed back by the provider webhook, is an echo."""
    maps = _maps()
    provider = FakeProvider()
    original = _issue()

    # 1) push atlas → external, stamp the link hash with what we sent
    ref = provider.create_issue(None, maps, "team_1", original)
    stored_hash = compute_sync_hash(original)

    # 2) the provider fires a webhook for that same write; map external → canonical
    event = provider.parse_webhook(maps, {"action": "updated", "external_id": ref.external_id})
    assert event is not None and event.canonical_issue is not None

    # 3) it must hash identically ⇒ recognized as our echo ⇒ suppressed
    assert is_echo(event.canonical_issue, stored_hash) is True


def test_external_change_after_push_is_not_an_echo():
    maps = _maps()
    provider = FakeProvider()
    original = _issue()
    ref = provider.create_issue(None, maps, "team_1", original)
    stored_hash = compute_sync_hash(original)

    # someone edits the issue in Linear (title + state change), then the webhook fires
    provider._issues[ref.external_id]["title"] = "Edited in Linear"
    provider._issues[ref.external_id]["state_id"] = "state_done"
    event = provider.parse_webhook(maps, {"action": "updated", "external_id": ref.external_id})

    assert is_echo(event.canonical_issue, stored_hash) is False   # real change ⇒ applied
    assert event.canonical_issue.title == "Edited in Linear"
    assert event.canonical_issue.status == "closed"               # mapped back via reverse


# ── models persist against the real schema (requires migration 0067 on the dev DB) ────
def test_project_sync_mapping_and_link_persist(db, support_ws, repo, make_issue):
    mapping = ProjectSyncMapping(
        workspace_id=support_ws.id,
        repository_id=repo.id,
        provider="linear",
        external_project_id="team_abc",
        external_project_name="Engineering",
        status_map=STATUS_MAP,
        priority_map=PRIORITY_MAP,
        label_map=LABEL_MAP,
    )
    db.add(mapping)
    db.flush()

    issue = make_issue()
    link = IssueSyncLink(
        workspace_id=support_ws.id,
        provider="linear",
        entity_type="issue",
        entity_id=issue.id,
        external_id="iss_1",
        external_key="ENG-1",
        external_url="https://linear.app/issue/iss_1",
        sync_hash=compute_sync_hash(_issue()),
        origin="atlas",
        last_direction="outbound",
    )
    db.add(link)
    db.flush()

    db.refresh(mapping)
    db.refresh(link)
    assert mapping.enabled is True                     # server_default
    assert mapping.direction == "both"
    assert mapping.auto_close_policy == "human_gated"
    assert mapping.status_map["closed"] == "state_done"
    assert link.provider == "linear" and link.entity_id == issue.id


def test_issue_sync_link_unique_per_atlas_entity(db, support_ws, repo, make_issue):
    issue = make_issue()
    common = dict(workspace_id=support_ws.id, provider="linear", entity_type="issue",
                  entity_id=issue.id)
    db.add(IssueSyncLink(external_id="iss_1", **common))
    db.flush()
    # a second link for the SAME (provider, entity_type, entity_id) must be rejected
    db.add(IssueSyncLink(external_id="iss_2", **common))
    with pytest.raises(IntegrityError):
        db.flush()
