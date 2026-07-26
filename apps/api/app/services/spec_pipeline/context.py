"""Typed request/response envelope for the staged spec pipeline (atlas #425).

:class:`SpecContext` is the single mutable accumulator threaded through every :class:`SpecStage`:
earlier stages fill its slices (creds, rubric, template, composed prompt) and later stages read
them (generate, persist, structure, finalize). :class:`StageResult` lets a stage steer the driver
(``ok`` / ``skip`` / ``halt`` / ``fail``) without raising. This module is deliberately data-only
(no DB/LLM imports) so stages are unit-testable against a hand-built context.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

STATUSES = ("ok", "skip", "halt", "fail")


@dataclass
class StageResult:
    """What a stage tells the driver.

    * ``ok``   — continue to the next stage (the default).
    * ``skip`` — this stage did nothing; continue (semantically identical to ``ok``, but explicit).
    * ``halt`` — stop the pipeline here and finalize with whatever the context already holds.
    * ``fail`` — abort; the run closes ``failed`` with ``outcome``.
    ``detail`` is merged into the run's outcome detail.
    """
    status: str = "ok"
    outcome: Optional[str] = None
    detail: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.status not in STATUSES:
            raise ValueError(f"invalid StageResult.status {self.status!r} (want one of {STATUSES})")


@dataclass
class SpecContext:
    """Everything a spec-generation run reads and produces, in one place.

    Mirrors the locals of the legacy ``SpecWriterEngine.execute()`` so the extracted stages behave
    identically. Only ``run`` is required at construction; every other field is filled by a stage.
    """
    run: Any

    # request — rehydrated from ``run.engine_input`` by the resolve_inputs stage
    params: dict = field(default_factory=dict)
    document: Any = None
    repository: Any = None
    repo_id: Any = None
    prompt: str = ""
    mode: str = ""
    reference_document_ids: list = field(default_factory=list)
    creds: Any = None

    # per-stage config from the active pipeline definition entry ({key, config})
    stage_config: dict = field(default_factory=dict)

    # run-timeline writer (RunEventWriter) + live streaming buffers
    events: Any = None
    thinking_buf: list = field(default_factory=list)
    text_buf: list = field(default_factory=list)

    # resolved prompt inputs
    rubric: Any = None
    template_slug: Any = None
    template_sections: list = field(default_factory=list)
    system: str = ""
    user: str = ""
    grounding: dict = field(default_factory=dict)
    retrieved_context: str = ""   # the retrieved grounding block, consumed by the ask_first stage (#428)

    # produced artifacts
    draft: str = ""
    body: str = ""
    open_questions: list = field(default_factory=list)
    revision: Any = None
    structure_summary: dict = field(default_factory=dict)
    new_questions: int = 0

    # output — the finalize stage sets these; the driver returns them as the RunOutcome
    outcome: Optional[str] = None
    detail: dict = field(default_factory=dict)

    def model(self) -> Optional[str]:
        """Effective model, matching the legacy ``params.get('model') or run.model or creds.model``."""
        return (self.params.get("model")
                or getattr(self.run, "model", None)
                or (getattr(self.creds, "model", None) if self.creds is not None else None))
