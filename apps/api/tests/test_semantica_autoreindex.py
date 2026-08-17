"""Event-driven Semantica refresh — gating + task disabled-path (atlas #622)."""
from __future__ import annotations

from app.core.config import settings
from app.api import semantica as sem_api
from app.tasks import semantica_tasks


def test_enqueue_reindex_gated(monkeypatch):
    calls = []
    from app import celery_app
    monkeypatch.setattr(celery_app.celery, "send_task", lambda *a, **k: calls.append((a, k)))

    monkeypatch.setattr(settings, "SEMANTICA_AUTO_REINDEX_ENABLED", False)
    sem_api._enqueue_reindex("document_revised", {"repository": {"id": "r1"}})
    assert calls == []                                   # flag off → no enqueue

    monkeypatch.setattr(settings, "SEMANTICA_AUTO_REINDEX_ENABLED", True)
    sem_api._enqueue_reindex("document_revised", {"repository": {"id": "r1"}})
    assert len(calls) == 1
    assert calls[0][0][0] == "semantica.reindex_workspace"
    assert calls[0][1]["kwargs"]["repository_id"] == "r1"

    # no ids in payload → nothing enqueued
    sem_api._enqueue_reindex("document_revised", {})
    assert len(calls) == 1


def test_reindex_task_disabled(monkeypatch):
    monkeypatch.setattr(settings, "SEMANTICA_INGEST_ENABLED", False)
    res = semantica_tasks.reindex_workspace_task.apply(
        kwargs={"workspace_id": "00000000-0000-0000-0000-000000000000"}).get()
    assert res["status"] == "disabled"


def test_enqueue_routes_entity_incremental(monkeypatch):
    """Entity-grain routing (atlas #631): a payload carrying an entity id enqueues reindex_entity;
    with incremental off, or no entity id, it falls back to reindex_workspace."""
    calls = []
    from app import celery_app
    monkeypatch.setattr(celery_app.celery, "send_task", lambda *a, **k: calls.append((a, k)))
    monkeypatch.setattr(settings, "SEMANTICA_AUTO_REINDEX_ENABLED", True)
    monkeypatch.setattr(settings, "SEMANTICA_INCREMENTAL_ENABLED", True)

    sem_api._enqueue_reindex("document_revised",
                             {"document": {"id": "d1"}, "repository": {"id": "r1"}})
    assert calls[-1][0][0] == "semantica.reindex_entity"
    assert calls[-1][1]["kwargs"] == {"kind": "doc", "entity_id": "d1",
                                      "workspace_id": None, "repository_id": "r1"}

    sem_api._enqueue_reindex("issue_state_changed",
                             {"issue": {"id": "i9"}, "repository": {"id": "r1"}})
    assert calls[-1][1]["kwargs"]["kind"] == "issue" and calls[-1][1]["kwargs"]["entity_id"] == "i9"

    # incremental OFF → workspace reindex even with an entity id
    monkeypatch.setattr(settings, "SEMANTICA_INCREMENTAL_ENABLED", False)
    sem_api._enqueue_reindex("document_revised",
                             {"document": {"id": "d2"}, "repository": {"id": "r1"}})
    assert calls[-1][0][0] == "semantica.reindex_workspace"


def test_reindex_entity_task_disabled(monkeypatch):
    monkeypatch.setattr(settings, "SEMANTICA_INGEST_ENABLED", False)
    res = semantica_tasks.reindex_entity_task.apply(
        kwargs={"kind": "doc", "entity_id": "d1", "workspace_id": "w1"}).get()
    assert res["status"] == "disabled"


def test_reindex_task_force_bypasses_debounce_and_requests_terms(monkeypatch):
    """The manual 'Reindex now' button (atlas #635) passes force=True + with_terms=True — a full,
    non-debounced pass — while events still debounce + go structural-only."""
    from app.services import semantica_ingest
    monkeypatch.setattr(settings, "SEMANTICA_INGEST_ENABLED", True)
    monkeypatch.setattr(settings, "GRAPH_SVC_URL", "https://g.example")
    monkeypatch.setattr(settings, "SEMANTICA_URL", None)
    monkeypatch.setattr(semantica_tasks, "_debounce_acquire", lambda *a, **k: False)  # would normally debounce
    monkeypatch.setattr(semantica_tasks, "_mark_fresh", lambda wid: None)
    seen = {}
    monkeypatch.setattr(semantica_ingest, "reindex_workspace",
                        lambda db, wid, with_terms=False: seen.update(wid=wid, with_terms=with_terms) or {"status": "pushed"})
    res = semantica_tasks.reindex_workspace_task.apply(
        kwargs={"workspace_id": "w1", "with_terms": True, "force": True}).get()
    assert res["status"] == "pushed" and seen["with_terms"] is True     # forced full pass
    res2 = semantica_tasks.reindex_workspace_task.apply(kwargs={"workspace_id": "w1"}).get()
    assert res2["status"] == "debounced"                                # unforced → debounce still applies


def test_reindex_workspace_task_gate_accepts_graph_svc_only(monkeypatch):
    """Regression (atlas #632): a GRAPH_SVC_URL-only config (no legacy SEMANTICA_URL) must NOT disable the
    workspace reindex — the gate previously checked SEMANTICA_URL only and silently no-op'd."""
    from app.services import semantica_ingest
    monkeypatch.setattr(settings, "SEMANTICA_INGEST_ENABLED", True)
    monkeypatch.setattr(settings, "GRAPH_SVC_URL", "https://graph-svc.example")
    monkeypatch.setattr(settings, "SEMANTICA_URL", None)
    monkeypatch.setattr(semantica_tasks, "_debounce_acquire", lambda *a, **k: True)
    monkeypatch.setattr(semantica_tasks, "_mark_fresh", lambda wid: None)
    monkeypatch.setattr(semantica_ingest, "reindex_workspace",
                        lambda db, wid, with_terms=False: {"status": "pushed", "namespace": f"ws_{wid}"})
    res = semantica_tasks.reindex_workspace_task.apply(kwargs={"workspace_id": "w1"}).get()
    assert res["status"] == "pushed"          # gate passed on GRAPH_SVC_URL alone, not "disabled"


class _FakeRedis:
    def __init__(self, val):
        self._val = val

    def get(self, _k):
        return self._val


def test_get_freshness_slo(monkeypatch):
    """Freshness SLO math (atlas #631): fresh→ok, past-SLO→stale+breached, missing→never+breached."""
    import redis
    monkeypatch.setattr(settings, "SEMANTICA_FRESHNESS_SLO_SECS", 100)
    now = 1_000_000

    monkeypatch.setattr(redis.Redis, "from_url", staticmethod(lambda *a, **k: _FakeRedis(str(now - 10).encode())))
    f = semantica_tasks.get_freshness("w1", now=now)
    assert f["status"] == "ok" and f["breached"] is False and f["staleness_secs"] == 10

    monkeypatch.setattr(redis.Redis, "from_url", staticmethod(lambda *a, **k: _FakeRedis(str(now - 5000).encode())))
    f = semantica_tasks.get_freshness("w1", now=now)
    assert f["status"] == "stale" and f["breached"] is True

    monkeypatch.setattr(redis.Redis, "from_url", staticmethod(lambda *a, **k: _FakeRedis(None)))
    f = semantica_tasks.get_freshness("w1", now=now)
    assert f["status"] == "never" and f["breached"] is True
