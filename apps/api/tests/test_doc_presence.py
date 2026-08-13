"""Live per-document presence (who's viewing/editing now) + the collaboration_mode scaffold.

Phase-2 of collaborative PRD writing. Presence is ephemeral (Redis, fail-safe to self-only)."""

from __future__ import annotations

import json
import time

import pytest

from app.services import doc_presence


class _FakeRedis:
    def __init__(self):
        self.h: dict = {}

    def ping(self):
        return True

    def hset(self, key, field, val):
        self.h.setdefault(key, {})[field] = val

    def hgetall(self, key):
        return dict(self.h.get(key, {}))

    def hdel(self, key, *fields):
        d = self.h.get(key, {})
        for f in fields:
            d.pop(f, None)

    def expire(self, key, ttl):
        pass


@pytest.fixture()
def fake_redis(monkeypatch):
    r = _FakeRedis()
    monkeypatch.setattr(doc_presence, "_redis", lambda: r)
    return r


def test_presence_heartbeat_and_list(fake_redis):
    doc_presence.heartbeat("d1", user_id="u1", name="alice", editing=True)
    doc_presence.heartbeat("d1", user_id="u2", name="bob", editing=False)
    present = {p["user_id"]: p for p in doc_presence.list_present("d1")}
    assert set(present) == {"u1", "u2"}
    assert present["u1"]["editing"] is True and present["u2"]["editing"] is False


def test_presence_prunes_stale(fake_redis):
    doc_presence.heartbeat("d1", user_id="u1", name="alice", editing=False)
    # backdate u1's heartbeat beyond the TTL → it should be pruned on read
    fake_redis.h["docpresence:d1"]["u1"] = json.dumps(
        {"name": "alice", "editing": False, "ts": time.time() - (doc_presence.TTL_SECONDS + 5)})
    assert doc_presence.list_present("d1") == []


def test_presence_leave(fake_redis):
    doc_presence.heartbeat("d1", user_id="u1", name="alice", editing=False)
    doc_presence.leave("d1", user_id="u1")
    assert doc_presence.list_present("d1") == []


def test_presence_self_only_when_redis_down(monkeypatch):
    monkeypatch.setattr(doc_presence, "_redis", lambda: None)   # Redis unavailable
    present = doc_presence.heartbeat("d1", user_id="u1", name="alice", editing=True)
    assert [p["user_id"] for p in present] == ["u1"]            # degrades to self, never errors


# ── endpoints + collaboration_mode ─────────────────────────────────────────────────

def _base(owner, repo, doc):
    return f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}"


def test_heartbeat_endpoint_lists_self(client, owner, repo, make_spec_doc, fake_redis):
    doc = make_spec_doc()
    r = client.post(f"{_base(owner, repo, doc)}/presence/heartbeat", json={"editing": True})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["you"] in [p["user_id"] for p in body["present"]]
    g = client.get(f"{_base(owner, repo, doc)}/presence")
    assert g.status_code == 200 and body["you"] in [p["user_id"] for p in g.json()["present"]]


def test_collaboration_mode_default_and_toggle(client, owner, repo, make_spec_doc):
    doc = make_spec_doc()
    r = client.get(_base(owner, repo, doc))
    assert r.status_code == 200 and r.json()["collaboration_mode"] == "async"    # default

    r2 = client.patch(_base(owner, repo, doc), json={"collaboration_mode": "live"})
    assert r2.status_code == 200 and r2.json()["collaboration_mode"] == "live"
    assert client.get(_base(owner, repo, doc)).json()["collaboration_mode"] == "live"


def test_collaboration_mode_rejects_bad_value(client, owner, repo, make_spec_doc):
    doc = make_spec_doc()
    r = client.patch(_base(owner, repo, doc), json={"collaboration_mode": "bogus"})
    assert r.status_code == 422
