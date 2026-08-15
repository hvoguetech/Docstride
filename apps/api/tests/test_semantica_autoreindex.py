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
