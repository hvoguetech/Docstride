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
    """Run a spec pipeline for ``run``. An explicit ``pipeline_slug`` wins; otherwise the pipeline is
    resolved from the run's ACTIVE WORKFLOW (repo → workspace → platform), since the pipeline is a
    property of the workflow (atlas #426)."""
    ctx = SpecContext(run=run)
    definition = get_pipeline(pipeline_slug) if pipeline_slug is not None else _active_definition(db, run)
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


def _active_definition(db, run) -> dict:
    """The pipeline bound to the run's active workflow (repo → workspace → platform → atlas-default).
    Resolves the run's Repository (or Workspace, for a project-less spec) and reads its active
    workflow's ``spec_pipeline``. Guarded: any failure falls back to the default pipeline so
    drafting never breaks on a resolution hiccup."""
    try:
        from app.models.repository import Repository
        from app.models.workspace import Workspace
        from app.services.workflows import resolve_active_pipeline
        repo = None
        if getattr(run, "repository_id", None):
            repo = db.query(Repository).filter(Repository.id == run.repository_id).first()
        ws = None
        if repo is None and getattr(run, "workspace_id", None):
            ws = db.query(Workspace).filter(Workspace.id == run.workspace_id).first()
        return resolve_active_pipeline(db, repository=repo, workspace=ws)
    except Exception:  # pragma: no cover - resolution must never break drafting
        logger.debug("active-pipeline resolution failed; using default", exc_info=True)
        return get_pipeline(None)
