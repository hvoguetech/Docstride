"""PipelineRuntime port (atlas #539) — the pluggable substrate a pipeline run executes on.

Mirrors the RunEngine / ConnectorEngine ports. A pipeline's ORCHESTRATION (node order, human gates,
data-flow, agent reasoning) is ours; this port decides HOW that orchestration is executed —
config-selected via ``settings.PIPELINE_RUNTIME``:

- ``inline``   — today's synchronous in-process executor (Celery task runs the node loop). DEFAULT;
                 behaviour-preserving. No crash recovery / idempotency / retries.
- ``langgraph``— durable: pipeline → LangGraph graph + Postgres checkpointer; gates = interrupts;
                 crash-recovery/resume from the checkpointer. (P1 build.)
- ``inngest``  — durable: pipeline run = an Inngest function; nodes = memoized ``step.run`` (idempotent
                 + retried); gates = ``step.waitForEvent``. (P1.5 build.)

Only ``inline`` is implemented today; the durable runtimes register as they land. A run's substrate is
chosen at launch by the current config; ``resolve_pipeline_runtime()`` returns it.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from ..core.config import settings


class PipelineRuntime(ABC):
    name: str = ""

    @abstractmethod
    def launch(self, pipeline_run_id: str) -> None:
        """Begin executing a freshly-created PipelineRun (from ``cursor`` 0)."""

    @abstractmethod
    def resume(self, pipeline_run_id: str) -> None:
        """Resume a paused ('waiting') run — continue from where it stopped."""


class InlineRuntime(PipelineRuntime):
    """Today's executor: enqueue a Celery task that walks the node loop synchronously in-process.
    Behaviour-identical to the pre-port dispatch — ``launch`` and ``resume`` both re-enqueue the
    same ``execute_pipeline`` task, which resumes from ``PipelineRun.cursor``."""

    name = "inline"

    def _enqueue(self, pipeline_run_id: str) -> None:
        from ..tasks.agent_tasks import execute_pipeline
        execute_pipeline.delay(pipeline_run_id)

    def launch(self, pipeline_run_id: str) -> None:
        self._enqueue(pipeline_run_id)

    def resume(self, pipeline_run_id: str) -> None:
        self._enqueue(pipeline_run_id)


_REGISTRY: dict[str, PipelineRuntime] = {"inline": InlineRuntime()}
DEFAULT_RUNTIME = "inline"


def register(runtime: PipelineRuntime) -> PipelineRuntime:
    _REGISTRY[runtime.name] = runtime
    return runtime


def resolve_pipeline_runtime() -> PipelineRuntime:
    """The configured pipeline runtime, falling back to ``inline`` when unset/unknown (fail-safe —
    a misconfigured runtime must not silently drop runs)."""
    return _REGISTRY.get(settings.PIPELINE_RUNTIME or DEFAULT_RUNTIME) or _REGISTRY[DEFAULT_RUNTIME]
