"""Unit tests for the staged spec-pipeline skeleton (atlas #425). Pure — no DB/LLM.

Covers the registry, the data-driven definitions, and the driver's control flow (ok/skip/halt/fail
+ detail merge). The full behavior-identical guarantee (flag ON == flag OFF) is held structurally
by keeping the legacy execute() body as the default path and extracting stages 1:1 from it; it is
exercised end-to-end at integration/deploy on a migrated DB.
"""
import pytest

from app.services.spec_pipeline import stages as _stages  # noqa: F401 — import registers built-ins
from app.services.spec_pipeline import definitions, driver, stage
from app.services.spec_pipeline.context import SpecContext, StageResult
from app.services.spec_pipeline.definitions import (
    ATLAS_DEFAULT_STAGES, DEFAULT_PIPELINE, get_pipeline, iter_stages)


def test_all_default_stages_registered():
    have = set(stage.available())
    for key in ATLAS_DEFAULT_STAGES:
        assert key in have, f"stage {key!r} not registered"


def test_atlas_default_order_matches_legacy():
    d = get_pipeline("atlas-default")
    assert [k for k, _ in iter_stages(d)] == ATLAS_DEFAULT_STAGES


def test_get_pipeline_fallback():
    assert get_pipeline("does-not-exist")["slug"] == DEFAULT_PIPELINE
    assert get_pipeline(None)["slug"] == DEFAULT_PIPELINE
    assert get_pipeline("  ")["slug"] == DEFAULT_PIPELINE
    assert get_pipeline("atlas-default")["slug"] == "atlas-default"


def test_iter_stages_normalizes_entry_forms():
    d = {"stages": ["a", {"key": "b", "config": {"x": 1}}, {"key": "c"}, {"config": {}}, ""]}
    assert list(iter_stages(d)) == [("a", {}), ("b", {"x": 1}), ("c", {})]


def test_stageresult_validates_status():
    with pytest.raises(ValueError):
        StageResult(status="bogus")
    assert StageResult().status == "ok"


def test_context_model_resolution():
    class R:
        model = "run-model"

    ctx = SpecContext(run=R())
    assert ctx.model() == "run-model"
    ctx.params = {"model": "param-model"}
    assert ctx.model() == "param-model"  # explicit param wins

    class C:
        model = "creds-model"

    ctx2 = SpecContext(run=object())     # no run.model, no param
    ctx2.creds = C()
    assert ctx2.model() == "creds-model"


class _Fake(stage.SpecStage):
    def __init__(self, key, status="ok", outcome=None, sink=None):
        self.key = key
        self._status = status
        self._outcome = outcome
        self._sink = sink

    def run(self, db, ctx):
        if self._sink is not None:
            self._sink.append(self.key)
        return StageResult(status=self._status, outcome=self._outcome, detail={self.key: True})


def _install(slug, fakes):
    for f in fakes:
        stage.register(f)
    definitions.SPEC_PIPELINES[slug] = {"slug": slug, "name": slug,
                                        "stages": [f.key for f in fakes]}


def test_driver_runs_all_ok_and_merges_detail():
    calls = []
    _install("_ok", [_Fake("s_a", sink=calls), _Fake("s_b", sink=calls)])
    out = driver.run_pipeline(None, object(), pipeline_slug="_ok")
    assert calls == ["s_a", "s_b"]
    assert out.status == "completed"
    assert out.detail.get("s_a") and out.detail.get("s_b")


def test_driver_halt_stops_remaining_stages():
    calls = []
    _install("_halt", [_Fake("h_a", sink=calls), _Fake("h_b", "halt", sink=calls),
                       _Fake("h_c", sink=calls)])
    out = driver.run_pipeline(None, object(), pipeline_slug="_halt")
    assert calls == ["h_a", "h_b"]           # h_c never runs
    assert out.status == "completed"


def test_driver_fail_returns_failed_outcome():
    calls = []
    _install("_fail", [_Fake("f_a", sink=calls),
                       _Fake("f_b", "fail", outcome="boom", sink=calls),
                       _Fake("f_c", sink=calls)])
    out = driver.run_pipeline(None, object(), pipeline_slug="_fail")
    assert calls == ["f_a", "f_b"]           # f_c never runs
    assert out.status == "failed"
    assert out.outcome == "boom"


def test_driver_skip_continues():
    calls = []
    _install("_skip", [_Fake("k_a", "skip", sink=calls), _Fake("k_b", sink=calls)])
    out = driver.run_pipeline(None, object(), pipeline_slug="_skip")
    assert calls == ["k_a", "k_b"]
    assert out.status == "completed"


def test_resolve_unknown_stage_raises():
    with pytest.raises(ValueError):
        stage.resolve("no_such_stage_xyz")


# ── P2: pipeline is a property of the active workflow (atlas #426) ────────────────

def test_builtins_declare_spec_pipeline():
    from app.services.workflows import WORKFLOWS
    from app.services.spec_pipeline.definitions import get_pipeline
    for slug, wf in WORKFLOWS.items():
        assert "spec_pipeline" in wf, f"workflow {slug!r} missing spec_pipeline"
        assert get_pipeline(wf["spec_pipeline"])["slug"]  # resolves (real or guarded fallback)


def test_resolve_active_pipeline_default_is_atlas_default():
    # No db → platform-default workflow (gstack) → its spec_pipeline (atlas-default today).
    from app.services.workflows import resolve_active_pipeline
    assert resolve_active_pipeline()["slug"] == "atlas-default"


def test_resolve_active_pipeline_reads_workflow_key(monkeypatch):
    from app.services import workflows
    definitions.SPEC_PIPELINES["_wf_test"] = {"slug": "_wf_test", "name": "t", "stages": ["finalize"]}
    monkeypatch.setattr(workflows, "resolve_active_workflow",
                        lambda *a, **k: {"slug": "_tmp", "spec_pipeline": "_wf_test"})
    assert workflows.resolve_active_pipeline()["slug"] == "_wf_test"


def test_resolve_active_pipeline_unknown_slug_falls_back(monkeypatch):
    from app.services import workflows
    monkeypatch.setattr(workflows, "resolve_active_workflow",
                        lambda *a, **k: {"slug": "x", "spec_pipeline": "does-not-exist"})
    assert workflows.resolve_active_pipeline()["slug"] == "atlas-default"


def test_driver_passes_per_stage_config_to_context():
    seen = {}

    class Recorder(stage.SpecStage):
        key = "cfg_recorder"

        def run(self, db, ctx):
            seen["config"] = dict(ctx.stage_config)
            return StageResult()

    stage.register(Recorder())
    definitions.SPEC_PIPELINES["_cfg"] = {
        "slug": "_cfg", "name": "c",
        "stages": [{"key": "cfg_recorder", "config": {"interleave_acs": True}}],
    }
    driver.run_pipeline(None, object(), pipeline_slug="_cfg")
    assert seen["config"] == {"interleave_acs": True}
