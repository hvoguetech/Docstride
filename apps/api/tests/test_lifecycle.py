"""Lifecycle / Sprint phase computation (atlas #384). Pure — no DB."""

from app.services.lifecycle import compute_phases, PHASE_ORDER


def _by_key(sig):
    return {p["key"]: p for p in compute_phases(sig)}


BASE = {"has_spec": False, "acs_total": 0, "acs_met": 0, "issue_status": "open",
        "issue_state": "open", "run_count": 0, "latest_run_status": "", "pr_count": 0,
        "released": False}


def test_all_seven_phases_in_order():
    phases = compute_phases(BASE)
    assert [p["key"] for p in phases] == list(PHASE_ORDER)


def test_fresh_issue_is_mostly_pending():
    p = _by_key(BASE)
    assert p["think"]["status"] == "pending"
    assert p["think"]["cta"]["target"] == "spec"
    assert p["plan"]["status"] == "pending"
    assert p["build"]["cta"]["target"] == "runs"


def test_spec_without_acs_makes_plan_active():
    p = _by_key({**BASE, "has_spec": True, "acs_total": 0})
    assert p["think"]["status"] == "done"
    assert p["plan"]["status"] == "active"


def test_spec_with_acs_makes_plan_done():
    p = _by_key({**BASE, "has_spec": True, "acs_total": 5})
    assert p["plan"]["status"] == "done" and "5" in p["plan"]["detail"]


def test_build_states_from_latest_run():
    assert _by_key({**BASE, "run_count": 1, "latest_run_status": "running"})["build"]["status"] == "active"
    assert _by_key({**BASE, "run_count": 2, "latest_run_status": "failed"})["build"]["status"] == "blocked"
    assert _by_key({**BASE, "run_count": 1, "latest_run_status": "completed"})["build"]["status"] == "done"


def test_test_phase_tracks_ac_progress():
    p = _by_key({**BASE, "has_spec": True, "acs_total": 4, "acs_met": 2})
    assert p["test"]["status"] == "active" and "2/4" in p["test"]["detail"]
    done = _by_key({**BASE, "has_spec": True, "acs_total": 4, "acs_met": 4})
    assert done["test"]["status"] == "done"


def test_dev_done_awaits_human_close():
    p = _by_key({**BASE, "issue_status": "dev_done", "has_spec": True, "acs_total": 1, "acs_met": 1})
    assert p["ship"]["status"] == "active" and p["ship"]["cta"]["target"] == "close"
    assert p["review"]["status"] == "done"


def test_closed_issue_is_shipped_and_reflected():
    p = _by_key({**BASE, "issue_state": "closed", "has_spec": True, "acs_total": 2, "acs_met": 2,
                 "run_count": 3, "latest_run_status": "completed", "pr_count": 1})
    assert p["ship"]["status"] == "done"
    assert p["reflect"]["status"] == "done" and "high churn" in p["reflect"]["detail"]


def test_current_pointer_is_first_non_done():
    from app.services.lifecycle import summary_for_issue  # noqa: F401  (import smoke)
    phases = compute_phases({**BASE, "has_spec": True, "acs_total": 2})
    current = next((p["key"] for p in phases if p["status"] != "done"), None)
    assert current == "build"  # think+plan done, build pending
