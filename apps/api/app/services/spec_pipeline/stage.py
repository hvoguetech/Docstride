"""SpecStage port + registry (atlas #425) — a finer-grained sibling of ``run_engine.RunEngine``.

Each stage performs one step of spec generation over a shared :class:`SpecContext`. Stages
self-register under a string ``key``; the driver resolves a pipeline's ordered keys to instances.
Mirrors ``run_engine.register`` / ``resolve`` (idempotent, last-registration-wins) so adding a
stage is "write a class + register it", never editing a dispatch table.
"""
from __future__ import annotations

from abc import ABC, abstractmethod

from app.services.spec_pipeline.context import SpecContext, StageResult

_REGISTRY: dict[str, "SpecStage"] = {}


class SpecStage(ABC):
    """Executes one step over the pipeline's :class:`SpecContext`. Reads config from
    ``ctx.stage_config``. Returns a :class:`StageResult`; may raise (the driver's caller fails the
    run on an unhandled exception, same as the legacy path)."""

    key: str = ""

    @abstractmethod
    def run(self, db, ctx: SpecContext) -> StageResult:
        raise NotImplementedError


def register(stage: "SpecStage") -> "SpecStage":
    """Register ``stage`` under its ``key`` (idempotent; last registration wins)."""
    if not getattr(stage, "key", ""):
        raise ValueError("SpecStage must declare a non-empty key")
    _REGISTRY[stage.key] = stage
    return stage


def resolve(key: str) -> "SpecStage":
    """The stage registered under ``key``; raises for an unknown key so a bad pipeline fails loudly."""
    stage = _REGISTRY.get(key)
    if stage is None:
        raise ValueError(f"no SpecStage registered for key {key!r}")
    return stage


def available() -> list[str]:
    """Registered stage keys (sorted). Imports the stages module first so the registry is populated
    regardless of caller — the driver imports it, but resolvers / API handlers (catalog, graph →
    stages) can run in a process where it hasn't been imported yet."""
    from app.services.spec_pipeline import stages as _stages  # noqa: F401 — ensure registered
    return sorted(_REGISTRY)


def catalog() -> list[dict]:
    """``[{key, label, description}]`` for every registered stage — the palette a pipeline editor
    (atlas #427) draws from. ``description`` is the first line of the stage class docstring."""
    from app.services.spec_pipeline import stages as _stages  # noqa: F401 — ensure stages registered
    out = []
    for key in sorted(_REGISTRY):
        doc = (_REGISTRY[key].__class__.__doc__ or "").strip()
        out.append({
            "key": key,
            "label": key.replace("_", " ").title(),
            "description": doc.split("\n", 1)[0].strip() if doc else "",
        })
    return out
