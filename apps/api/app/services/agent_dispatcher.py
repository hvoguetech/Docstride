"""AgentDispatcher port — how a launched run gets handed to a worker (atlas #259, M1).

Kept deliberately thin and Inngest-clean: the dispatcher's whole job is "run ``run_id`` has been
opened + its engine_input persisted; go execute it." The payload is the ``run_id`` and nothing
else — all state rehydrates from the DB in ``execute_agent_run`` (see tasks/agent_tasks). That
constraint is what makes swapping the queue driver (Celery → Inngest → …) a change *here* only,
never a rewrite of the run logic.

``CeleryDispatcher`` is the driver today (enqueues onto the existing Celery/Redis queue).
``InlineDispatcher`` runs the entrypoint synchronously — for tests and for a no-broker context.
``get_dispatcher()`` is the single seam the app calls; today it returns the Celery driver.
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod

logger = logging.getLogger(__name__)


class AgentDispatcher(ABC):
    """Hands an already-opened run (by id) to a worker for execution."""

    @abstractmethod
    def dispatch(self, run_id: str) -> None:
        raise NotImplementedError


class CeleryDispatcher(AgentDispatcher):
    """Enqueue the engine-agnostic entrypoint onto Celery. Thin payload = run_id only."""

    def dispatch(self, run_id: str) -> None:
        # Imported here to avoid a circular import at module load
        # (agent_tasks → run_engine → services; dispatcher is imported by API layers).
        from ..tasks.agent_tasks import execute_agent_run
        execute_agent_run.delay(run_id)


class InlineDispatcher(AgentDispatcher):
    """Run the entrypoint in-process, synchronously (tests / no-broker environments)."""

    def dispatch(self, run_id: str) -> None:
        from ..tasks.agent_tasks import execute_agent_run
        execute_agent_run.run(run_id)


_CELERY = CeleryDispatcher()
_INLINE = InlineDispatcher()


def get_dispatcher() -> AgentDispatcher:
    """The active dispatch driver — the single swap point (Inngest et al. tomorrow).

    Celery in the cloud edition; **inline** in the single-machine local edition
    (EDITION=local) so launched runs execute in-process with no Redis and no separate
    worker (atlas #430). An explicit RUN_DISPATCHER ('celery' | 'inline') forces a driver
    regardless of edition."""
    from ..core.config import settings
    choice = (getattr(settings, "RUN_DISPATCHER", "auto") or "auto").strip().lower()
    if choice == "inline":
        return _INLINE
    if choice == "celery":
        return _CELERY
    return _INLINE if settings.is_local_edition else _CELERY


def inline_dispatcher() -> AgentDispatcher:
    """The synchronous driver, for callers that must run the entrypoint without a worker."""
    return _INLINE
