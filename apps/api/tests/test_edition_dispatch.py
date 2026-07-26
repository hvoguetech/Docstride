"""The edition dispatch seam (epic #429 / atlas #430).

get_dispatcher() is the single swap point: Celery in the cloud edition, inline in the
local single-machine edition (EDITION=local), with an explicit RUN_DISPATCHER override.
"""

from app.core.config import settings
from app.services import agent_dispatcher
from app.services.agent_dispatcher import CeleryDispatcher, InlineDispatcher


def test_default_edition_is_cloud_and_dispatches_celery(monkeypatch):
    monkeypatch.setattr(settings, "EDITION", "cloud")
    monkeypatch.setattr(settings, "RUN_DISPATCHER", "auto")
    assert settings.is_local_edition is False
    assert isinstance(agent_dispatcher.get_dispatcher(), CeleryDispatcher)


def test_local_edition_dispatches_inline(monkeypatch):
    monkeypatch.setattr(settings, "EDITION", "local")
    monkeypatch.setattr(settings, "RUN_DISPATCHER", "auto")
    assert settings.is_local_edition is True
    assert isinstance(agent_dispatcher.get_dispatcher(), InlineDispatcher)


def test_run_dispatcher_override_wins_over_edition(monkeypatch):
    # Explicit inline even in cloud...
    monkeypatch.setattr(settings, "EDITION", "cloud")
    monkeypatch.setattr(settings, "RUN_DISPATCHER", "inline")
    assert isinstance(agent_dispatcher.get_dispatcher(), InlineDispatcher)
    # ...and explicit celery even in local.
    monkeypatch.setattr(settings, "EDITION", "local")
    monkeypatch.setattr(settings, "RUN_DISPATCHER", "celery")
    assert isinstance(agent_dispatcher.get_dispatcher(), CeleryDispatcher)
