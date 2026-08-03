"""Inngest pipeline runtime scaffold (atlas #539 P1.5) — gating + fail-safe resolution.

Verifies the runtime is INERT unless INNGEST_ENABLED and that PIPELINE_RUNTIME=inngest fails safe to
inline until the runtime is deliberately registered. No live Inngest server is required — building the
client + function definitions is offline; sending events (which would need a server) is not exercised."""

import pytest

from app.core.config import settings
from app.services import inngest_runtime as IR, pipeline_runtime as PRT


@pytest.fixture(autouse=True)
def _reset_registry():
    """Keep the shared PipelineRuntime registry clean across tests."""
    yield
    PRT._REGISTRY.pop("inngest", None)
    IR._client = None
    IR._functions = None


def test_inert_when_disabled(monkeypatch):
    monkeypatch.setattr(settings, "INNGEST_ENABLED", False, raising=False)
    assert IR.register_if_enabled() is None
    assert "inngest" not in PRT._REGISTRY


def test_pipeline_runtime_inngest_failsafe_to_inline_when_unregistered(monkeypatch):
    # Selecting inngest while it isn't registered must fall back to inline, never drop the run.
    monkeypatch.setattr(settings, "INNGEST_ENABLED", False, raising=False)
    monkeypatch.setattr(settings, "PIPELINE_RUNTIME", "inngest", raising=False)
    assert PRT.resolve_pipeline_runtime().name == "inline"


def test_registers_and_resolves_when_enabled(monkeypatch):
    monkeypatch.setattr(settings, "INNGEST_ENABLED", True, raising=False)
    rt = IR.register_if_enabled()
    assert rt is not None and rt.name == "inngest"
    monkeypatch.setattr(settings, "PIPELINE_RUNTIME", "inngest", raising=False)
    assert PRT.resolve_pipeline_runtime().name == "inngest"


def test_functions_build_offline_when_enabled(monkeypatch):
    monkeypatch.setattr(settings, "INNGEST_ENABLED", True, raising=False)
    fns = IR.build_functions()
    assert len(fns) == 1  # one function handling both launch + resume events


def test_mount_is_noop_when_disabled(monkeypatch):
    from fastapi import FastAPI
    monkeypatch.setattr(settings, "INNGEST_ENABLED", False, raising=False)
    app = FastAPI()
    before = len(app.routes)
    assert IR.mount(app) is False
    assert len(app.routes) == before  # no serve endpoint added
