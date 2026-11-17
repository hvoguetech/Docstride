"""Stale-save warning on tracks: saving a track's phases from an old copy stops with a 409 instead of
silently overwriting what someone else saved in between.

A track carries ``updated_at``; the page sends it back with Save as ``expected_updated_at``. A phase edit
rewrites phase_templates rows and never touches the track row, so ``set_track_phases`` moves the stamp itself.
The field is optional — agents, scripts and old browser tabs that leave it out save exactly as before.

DB-backed; skips when the dev Postgres is unreachable (conftest). The two-saves-at-once race is in
tests/test_concurrency.py (it needs real, separate connections)."""
from __future__ import annotations

import pytest

from app.services.phases import TRACK_CHANGED

IMPLEMENT = {"key": "implement", "label": "Implement", "owner": {"kind": "agent_role", "role": "developer"}}
REVIEW = {"key": "review", "label": "Review", "owner": {"kind": "person"}}
LEGAL = {"key": "legal", "label": "Legal review", "owner": {"kind": "person"}}
PEER = {"key": "review", "label": "Peer review", "owner": {"kind": "person"}}


@pytest.fixture()
def ws_repo(db, repo, support_ws):
    repo.workspace_id = support_ws.id
    db.flush()
    return repo


def _tracks(ws):
    return f"/api/v1/workspaces/{ws.slug}/tracks"


def _create(client, ws, key, label, phases=None, **extra):
    r = client.post(_tracks(ws), json={"key": key, "label": label, **({"phases": phases} if phases else {}), **extra})
    assert r.status_code == 201, r.text
    return r.json()


def _get(client, ws, track_id):
    return next(t for t in client.get(_tracks(ws)).json()["tracks"] if t["id"] == track_id)


def _save(client, ws, track, phases, **extra):
    return client.put(f"{_tracks(ws)}/{track['id']}/phases", json={"phases": phases, **extra})


def test_a_track_carries_its_version_stamp(client, support_ws, ws_repo):
    t = _create(client, support_ws, "docs", "Docs", [IMPLEMENT, REVIEW])
    assert isinstance(t["updated_at"], str) and t["updated_at"]
    assert _get(client, support_ws, t["id"])["updated_at"] == t["updated_at"]


def test_a_save_with_the_current_stamp_works_and_moves_the_stamp(client, support_ws, ws_repo):
    t = _create(client, support_ws, "docs", "Docs", [IMPLEMENT, REVIEW])
    r = _save(client, support_ws, t, [IMPLEMENT, LEGAL, REVIEW], expected_updated_at=t["updated_at"])
    assert r.status_code == 200, r.text
    saved = r.json()
    assert [p["key"] for p in saved["phases"]] == ["implement", "legal", "review"]
    assert saved["updated_at"] != t["updated_at"]                      # a phase edit moves the stamp
    assert _get(client, support_ws, t["id"])["updated_at"] == saved["updated_at"]


def test_a_save_from_an_old_copy_is_refused_and_changes_nothing(client, support_ws, ws_repo):
    t = _create(client, support_ws, "docs", "Docs", [IMPLEMENT, REVIEW])
    old = t["updated_at"]
    # The first person saves …
    assert _save(client, support_ws, t, [IMPLEMENT, LEGAL, REVIEW], expected_updated_at=old).status_code == 200
    # … the second one still has the old copy.
    r = _save(client, support_ws, t, [IMPLEMENT, PEER], expected_updated_at=old)
    assert r.status_code == 409
    body = r.json()
    assert body["detail"] == TRACK_CHANGED == "Someone else changed this track while you were editing it. Reload to see their version."
    assert body["code"] == "track_changed"
    assert [p["key"] for p in body["track"]["phases"]] == ["implement", "legal", "review"]   # their version, for the page
    now = _get(client, support_ws, t["id"])
    assert [p["label"] for p in now["phases"]] == ["Implement", "Legal review", "Review"]   # nothing was overwritten
    assert body["track"]["updated_at"] == now["updated_at"]


def test_a_save_without_the_stamp_still_works(client, support_ws, ws_repo):
    """Agents, scripts and old browser tabs don't send it."""
    t = _create(client, support_ws, "docs", "Docs", [IMPLEMENT, REVIEW])
    assert _save(client, support_ws, t, [IMPLEMENT, LEGAL, REVIEW]).status_code == 200
    assert _save(client, support_ws, t, [IMPLEMENT, PEER]).status_code == 200      # last write wins, as before
    assert [p["label"] for p in _get(client, support_ws, t["id"])["phases"]] == ["Implement", "Peer review"]


def test_save_mine_anyway_uses_the_current_stamp(client, support_ws, ws_repo):
    t = _create(client, support_ws, "docs", "Docs", [IMPLEMENT, REVIEW])
    assert _save(client, support_ws, t, [IMPLEMENT, LEGAL, REVIEW], expected_updated_at=t["updated_at"]).status_code == 200
    stale = _save(client, support_ws, t, [IMPLEMENT, PEER], expected_updated_at=t["updated_at"])
    assert stale.status_code == 409
    fresh = stale.json()["track"]["updated_at"]                     # the page re-reads it and saves over
    r = _save(client, support_ws, t, [IMPLEMENT, PEER], expected_updated_at=fresh)
    assert r.status_code == 200
    assert [p["label"] for p in r.json()["phases"]] == ["Implement", "Peer review"]


def test_a_third_change_meanwhile_is_caught_again(client, support_ws, ws_repo):
    t = _create(client, support_ws, "docs", "Docs", [IMPLEMENT, REVIEW])
    first = _save(client, support_ws, t, [IMPLEMENT, LEGAL, REVIEW], expected_updated_at=t["updated_at"]).json()
    seen = first["updated_at"]                                       # what someone's editor now shows
    assert _save(client, support_ws, t, [IMPLEMENT, REVIEW], expected_updated_at=seen).status_code == 200
    assert _save(client, support_ws, t, [IMPLEMENT, PEER], expected_updated_at=seen).status_code == 409


def test_a_stamp_without_a_time_zone_is_read_as_utc(client, support_ws, ws_repo):
    t = _create(client, support_ws, "docs", "Docs", [IMPLEMENT, REVIEW])
    naive = t["updated_at"].replace("+00:00", "")
    assert _save(client, support_ws, t, [IMPLEMENT, LEGAL, REVIEW], expected_updated_at=naive).status_code == 200


def test_a_child_track_checks_its_own_stamp(client, support_ws, ws_repo):
    parent = _create(client, support_ws, "mobile", "Mobile", [IMPLEMENT, REVIEW])
    child = _create(client, support_ws, "ios", "iOS", parent_track_id=parent["id"])
    old = child["updated_at"]
    r = _save(client, support_ws, child, [IMPLEMENT, LEGAL, REVIEW], expected_updated_at=old)
    assert r.status_code == 200 and r.json()["updated_at"] != old
    assert _save(client, support_ws, child, [IMPLEMENT, PEER], expected_updated_at=old).status_code == 409


def test_renaming_a_track_also_makes_older_copies_stale(client, db, support_ws, ws_repo):
    """Rename, make-default and extends-from are single quick changes: they are not checked themselves
    (last write wins), but they do move the stamp, so a phase save from before them is stopped and asks."""
    from sqlalchemy import func, text
    from app.models.track import Track
    t = _create(client, support_ws, "docs", "Docs", [IMPLEMENT, REVIEW])
    # The whole test runs in one database transaction, so now() never advances here. Make the copy the editor
    # loaded "a minute old", as it would be between two real requests.
    db.query(Track).filter(Track.id == t["id"]).update({Track.updated_at: func.now() - text("interval '1 minute'")},
                                                       synchronize_session=False)
    db.flush(); db.expire_all()
    loaded = _get(client, support_ws, t["id"])["updated_at"]
    assert client.patch(f"{_tracks(support_ws)}/{t['id']}", json={"label": "Documents"}).status_code == 200
    assert _get(client, support_ws, t["id"])["updated_at"] != loaded
    assert _save(client, support_ws, t, [IMPLEMENT, LEGAL, REVIEW], expected_updated_at=loaded).status_code == 409


def test_only_managers_get_a_conflict_answer(client, db, support_ws, ws_repo, make_user):
    """The stamp check sits behind the permission check: a non-manager is refused, not told what changed."""
    t = _create(client, support_ws, "docs", "Docs", [IMPLEMENT, REVIEW])
    client.set_user(make_user(user_type="human"))
    r = _save(client, support_ws, t, [IMPLEMENT, PEER], expected_updated_at="2000-01-01T00:00:00+00:00")
    assert r.status_code in (403, 404)
    assert "track" not in r.json()
