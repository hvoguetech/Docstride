"""Cross-worker Casbin policy watcher wiring (fixes multi-worker role staleness).

The watcher itself needs Redis + multiple processes to exercise end-to-end; here we lock in the
process-local contract get_enforcer relies on: notify is a no-op without a watcher, notify
publishes when one is set, the watcher is OFF under pytest, and an unreachable Redis raises so the
enforcer falls back cleanly.
"""

import pytest

from app.rbac import enforcer as E


def test_notify_is_noop_without_watcher(monkeypatch):
    monkeypatch.setattr(E, "_watcher", None)
    E._notify_policy_changed()  # must not raise


def test_notify_publishes_with_watcher(monkeypatch):
    calls = {"n": 0}

    class FakeWatcher:
        def publish(self):
            calls["n"] += 1

    monkeypatch.setattr(E, "_watcher", FakeWatcher())
    E._notify_policy_changed()
    assert calls["n"] == 1


def test_watcher_off_under_pytest():
    # get_enforcer must not spin up a Redis watcher during the test run.
    E.get_enforcer()
    assert E._watcher is None


def test_watcher_raises_when_redis_unreachable():
    # The fallback contract: unreachable Redis → constructor raises → get_enforcer uses the
    # plain in-process enforcer instead.
    import socket
    with socket.socket() as sock:   # a port that is free right now (a fixed one may be in use on a dev box)
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    with pytest.raises(Exception):
        E._PolicyWatcher(f"redis://127.0.0.1:{port}/0")  # nothing listening on this port
