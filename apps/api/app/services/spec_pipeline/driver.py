"""Driver that runs a resolved spec pipeline over one AgentRun (atlas #425).

Replaces the monolithic body of ``SpecWriterEngine.execute()`` when ``SPEC_PIPELINE_ENABLED`` is
on: build a :class:`SpecContext`, run each stage in order, honor :class:`StageResult` control flow
(``skip`` / ``halt`` / ``fail``), and return the same :class:`RunOutcome` the legacy path returned.
An unhandled exception propagates to ``tasks.agent_tasks.execute_agent_run``, which fails the run —
identical to the legacy path.
"""
from __future__ import annotations

import logging
from typing import Optional

from app.services.run_engine import RunOutcome
from app.services.spec_pipeline import stages as _stages  # noqa: F401 — import registers the stages
from app.services.spec_pipeline.context import SpecContext
from app.services.spec_pipeline.definitions import get_pipeline, iter_stages
from app.services.spec_pipeline.stage import resolve

logger = logging.getLogger(__name__)


def run_pipeline(db, run, *, pipeline_slug: Optional[str] = None) -> RunOutcome:
    """Run the ``pipeline_slug`` pipeline (default ``atlas-default``) for ``run``.

    ``pipeline_slug`` is explicit for now; #426 wires it to the active workflow's ``spec_pipeline``.
    """
    ctx = SpecContext(run=run)
    definition = get_pipeline(pipeline_slug)
    for key, config in iter_stages(definition):
        stage = resolve(key)
        ctx.stage_config = config
        result = stage.run(db, ctx)
        if result.detail:
            ctx.detail.update(result.detail)
        if result.status == "fail":
            logger.info("spec pipeline %s: stage %s failed: %s",
                        definition.get("slug"), key, result.outcome)
            return RunOutcome(status="failed", outcome=result.outcome or f"stage {key!r} failed")
        if result.status == "halt":
            logger.debug("spec pipeline %s: halted at stage %s", definition.get("slug"), key)
            break
    return RunOutcome(status="completed", outcome=ctx.outcome, detail=ctx.detail)
