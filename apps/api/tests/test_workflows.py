"""Workflow registry + workflow-driven phase computation (atlas #387). Pure — no DB."""

from app.services import workflows as w
from app.services.lifecycle import RULES, compute_phases

BASE = {"has_spec": False, "acs_total": 0, "acs_met": 0, "issue_status": "open",
        "issue_state": "open", "run_count": 0, "latest_run_status": "", "pr_count": 0,
        "released": False}


def test_default_and_unknown_slug_fall_back_to_gstack():
    assert w.get_workflow(None)["slug"] == "gstack"
    assert w.get_workflow("nope")["slug"] == "gstack"
    assert w.get_workflow("spec-kit")["slug"] == "spec-kit"


def test_all_builtin_phase_rules_exist_in_library():
    for wf in w.WORKFLOWS.values():
        for ph in wf["phases"]:
            assert ph["rule"] in RULES, f"{wf['slug']}: unknown rule {ph['rule']}"


def test_available_lists_the_four_builtins():
    slugs = {a["slug"] for a in w.available()}
    assert {"gstack", "spec-kit", "kiro", "atlas-native"} <= slugs


def test_compute_phases_uses_the_workflows_labels_and_order():
    sk = w.get_workflow("spec-kit")
    phases = compute_phases(BASE, sk["phases"])
    assert [p["key"] for p in phases] == ["specify", "plan", "tasks", "implement", "verify", "ship"]
    assert phases[0]["label"] == "Specify"


def test_kiro_and_native_order():
    kiro = [p["key"] for p in compute_phases(BASE, w.get_workflow("kiro")["phases"])]
    assert kiro == ["requirements", "design", "tasks", "execute", "ship"]
    native = compute_phases(BASE, w.get_workflow("atlas-native")["phases"])
    assert native[0]["label"] == "Spec"


def test_resolve_active_slug_defaults_without_db():
    # No DB / no scope → platform default, marked as 'default'.
    slug, source = w.resolve_active_slug(None)
    assert slug == "gstack" and source == "default"
    assert w.resolve_active_workflow(None)["slug"] == "gstack"


def test_shared_rule_same_status_across_workflows():
    # spec_linked drives both gstack "Think" and spec-kit "Specify"; same signal → same status.
    sig = {**BASE, "has_spec": True}
    g = {p["key"]: p for p in compute_phases(sig, w.get_workflow("gstack")["phases"])}
    s = {p["key"]: p for p in compute_phases(sig, w.get_workflow("spec-kit")["phases"])}
    assert g["think"]["status"] == "done" and s["specify"]["status"] == "done"
