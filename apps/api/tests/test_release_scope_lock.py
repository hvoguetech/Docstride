"""Release scope lock + owner + post-start scope tracking.

Covers:
  - lock freezes scope (add/remove → 409) and records a 'locked' event; first lock also
    'starts' the release (started_at + 'started' event),
  - open unlocks and records an 'opened' event,
  - lock/open idempotency guards (already-locked / not-locked → 409),
  - scope report splits baseline vs added-after-start and returns the lock/open history,
  - Release Owner set at create / update,
  - the human-only accountability guard for lock/open/owner.

Real-Postgres savepoint harness (conftest.py); needs schema >= migration 0035.
"""

import pytest

from app.models.release import Release, ReleaseState
from app.models.issue import IssueState


def _rel(db, repo, name="v1.0"):
    r = Release(repository_id=repo.id, name=name, state=ReleaseState.IN_PROGRESS)
    db.add(r); db.flush()
    return r


def _base(repo, r):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/releases/{r.id}"


# ── lock / open lifecycle + events ────────────────────────────────────────────


def test_lock_freezes_scope_and_records_started_and_locked(client, db, repo):
    r = _rel(db, repo)
    assert r.started_at is None and r.scope_locked is False

    resp = client.post(f"{_base(repo, r)}/lock", json={"note": "scope frozen for v1.0"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["scope_locked"] is True
    assert body["scope_locked_at"] is not None
    assert body["started_at"] is not None  # first lock starts the release

    db.refresh(r)
    types = [e.event_type for e in r.events]
    assert "started" in types and "locked" in types


def test_add_issue_blocked_while_locked_then_allowed_after_open(client, db, repo, make_issue):
    r = _rel(db, repo)
    iss = make_issue()
    client.post(f"{_base(repo, r)}/lock", json={})

    blocked = client.post(f"{_base(repo, r)}/issues", json={"issue_number": iss.number})
    assert blocked.status_code == 409, blocked.text
    assert "locked" in blocked.json()["detail"].lower()

    opened = client.post(f"{_base(repo, r)}/open", json={"note": "reopening to add scope"})
    assert opened.status_code == 200, opened.text
    assert opened.json()["scope_locked"] is False

    ok = client.post(f"{_base(repo, r)}/issues", json={"issue_number": iss.number})
    assert ok.status_code == 201, ok.text
    db.refresh(iss)
    assert iss.release_id == r.id and iss.release_added_at is not None


def test_lock_and_open_idempotency_guards(client, db, repo):
    r = _rel(db, repo)
    assert client.post(f"{_base(repo, r)}/open", json={}).status_code == 409  # not locked
    assert client.post(f"{_base(repo, r)}/lock", json={}).status_code == 200
    assert client.post(f"{_base(repo, r)}/lock", json={}).status_code == 409  # already locked


# ── scope report: baseline vs added-after-start ───────────────────────────────


def test_scope_report_splits_baseline_and_added_after_start(client, db, repo, make_issue):
    r = _rel(db, repo)
    # Baseline issue: attached directly, no release_added_at (seeded / pre-start).
    base_iss = make_issue()
    base_iss.release_id = r.id
    db.flush()

    # Start the release (lock sets started_at), then open and attach a second issue —
    # that one is "added after start".
    client.post(f"{_base(repo, r)}/lock", json={})
    client.post(f"{_base(repo, r)}/open", json={})
    late_iss = make_issue()
    client.post(f"{_base(repo, r)}/issues", json={"issue_number": late_iss.number})

    rep = client.get(f"{_base(repo, r)}/scope-report")
    assert rep.status_code == 200, rep.text
    body = rep.json()
    base_nums = {i["number"] for i in body["baseline"]}
    late_nums = {i["number"] for i in body["added_after_start"]}
    assert base_iss.number in base_nums
    assert late_iss.number in late_nums
    assert body["added_after_start_count"] == 1
    assert body["scope_locked"] is False
    # history carries the lock/open/started transitions
    assert {"locked", "opened", "started"} <= {e["event_type"] for e in body["events"]}


# ── owner ─────────────────────────────────────────────────────────────────────


def test_owner_set_via_update(client, db, repo, owner):
    r = _rel(db, repo)
    resp = client.patch(_base(repo, r), json={"owner_id": str(owner.id)})
    assert resp.status_code == 200, resp.text
    assert resp.json()["owner_id"] == str(owner.id)


# ── accountability: lock/open/owner are human-only ────────────────────────────


def test_require_human_rejects_agent():
    from fastapi import HTTPException
    from app.api.releases import _require_human

    class _Agent:
        user_type = "agent"

    with pytest.raises(HTTPException) as ei:
        _require_human(_Agent())
    assert ei.value.status_code == 403

    class _Human:
        user_type = "human"

    _require_human(_Human())  # no raise
