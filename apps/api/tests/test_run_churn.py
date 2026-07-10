"""Loop/churn detector unit tests (atlas #235).

Pure tests over the detection functions in app.api.run_analysis — no DB, no HTTP.
Events are duck-typed SimpleNamespaces exposing type/tool_name/payload/is_error/preview,
matching what analyze_churn reads. The central assertion is the DISCRIMINATOR: a run
that repeats WITHOUT progress (same error back-to-back) is flagged; a run that repeats
WHILE progressing (errors keep changing) or that shipped (progress artifact) is not.
"""

from types import SimpleNamespace

from app.api.run_analysis import (
    analyze_churn,
    _error_signature,
    _dominant_motif,
    _error_stagnation,
    _failing_step_stagnation,
    _test_fail_edit_cycles,
    _step_token,
    CHURN_MIN_REPEAT,
)


def ev(type, tool=None, payload=None, is_error=False, preview=None):
    return SimpleNamespace(
        type=type, tool_name=tool, payload=payload or {}, is_error=is_error, preview=preview
    )


def edit(fp="a.py"):
    return ev("tool_use", "Edit", {"file_path": fp})


def run_test(cmd="pytest -q"):
    return ev("tool_use", "Bash", {"command": cmd})


def fail(msg):
    return ev("error", "Bash", is_error=True, preview=msg)


# ── error signature normalization ────────────────────────────────────────────
def test_error_signature_collapses_superficial_variation():
    # Same failure, different durations/exit detail -> same signature.
    a = _error_signature("Exit code 143\nCommand timed out after 2m 0s\nwaited")
    b = _error_signature("Exit code 137\nCommand timed out after 5m 30s\nwaited")
    assert a == b and a
    # tool_use_error wrapper + trailing punctuation don't matter.
    c = _error_signature("<tool_use_error>File has not been read yet.</tool_use_error>")
    d = _error_signature("File has not been read yet.")
    assert c == d and c
    # Genuinely different errors -> different signatures.
    assert _error_signature("AssertionError: boom") != _error_signature("ImportError: nope")
    assert _error_signature("") == ""


# ── motif / periodicity ──────────────────────────────────────────────────────
def test_dominant_motif_finds_repeated_cycle():
    seq = ["Edit:a.py", "Bash:pytest", "Edit:a.py", "Bash:pytest", "Edit:a.py", "Bash:pytest"]
    m = _dominant_motif(seq)
    assert m["period"] == 2 and m["repeat_count"] == 3 and m["steps"] == ["Edit:a.py", "Bash:pytest"]


def test_dominant_motif_no_false_repeat_on_distinct_steps():
    seq = ["Read:a", "Read:b", "Read:c", "Edit:a", "Bash:x"]
    assert _dominant_motif(seq)["repeat_count"] == 1


def test_step_token_uses_salient_payload():
    assert _step_token(edit("x.py")) == "Edit:x.py"
    assert _step_token(run_test("pytest -q")) == "Bash:pytest -q"


# ── error stagnation streak ──────────────────────────────────────────────────
def test_error_stagnation_streak_vs_changing():
    stuck = [fail("AssertionError: expected 3 got 4")] * 4
    s = _error_stagnation(stuck)
    assert s["max_streak"] == 4 and s["distinct"] == 1 and s["signature"]
    changing = [fail("AssertionError: a"), fail("ImportError: b"), fail("NameError: c")]
    s2 = _error_stagnation(changing)
    assert s2["max_streak"] == 1 and s2["distinct"] == 3 and s2["signature"] is None


def test_test_fail_edit_cycles_counted():
    events = []
    for _ in range(4):
        events += [edit("a.py"), run_test(), fail("AssertionError: x")]
    # 4 loop iterations -> 3 cycles (each counted when the next test re-runs).
    assert _test_fail_edit_cycles(events) == 3


# ── the discriminator: repetition WITH vs WITHOUT progress ───────────────────
def _looping_run():
    events = []
    for _ in range(4):
        events += [edit("a.py"), run_test(), fail("AssertionError: expected 3 got 4")]
    return events


def test_flags_loop_without_progress():
    a = analyze_churn(_looping_run(), has_progress_artifact=False)
    assert a["likely_looping"] is True
    assert a["churn_score"] >= CHURN_MIN_REPEAT
    assert a["error_stagnation"]["max_streak"] >= CHURN_MIN_REPEAT  # the driver
    assert a["failing_step"]["step"] == "Bash:pytest -q"  # the stuck step is identified
    assert a["reasons"]  # evidence exposed


def test_failing_step_stagnation_couples_step_and_error():
    events = []
    for _ in range(3):
        events += [run_test(), fail("AssertionError: expected 3 got 4")]
    s = _failing_step_stagnation(events)
    assert s["max_streak"] == 3 and s["step"] == "Bash:pytest -q" and s["signature"]


def test_repeated_successful_tool_plus_unrelated_errors_not_flagged():
    # Regression for the real-transcript false positive: a query tool repeated many
    # times (no failures) + a couple of unrelated, short errors must NOT read as a
    # loop. Repetition and failure must be COUPLED on the same failing step, not
    # merely both present somewhere in the run.
    events = [ev("tool_use", "mcp__ros__list_issues") for _ in range(8)]
    events += [
        edit("x.py"), fail("File has not been read yet"),
        edit("x.py"), fail("File has not been read yet"),
    ]
    a = analyze_churn(events, has_progress_artifact=False)
    assert a["likely_looping"] is False  # streak of 2 < threshold; queries never failed


def test_does_not_flag_when_errors_change():
    # Same repetition shape, but each failure is different -> progressing, not stuck.
    events = []
    for i in range(4):
        events += [edit("a.py"), run_test(), fail(f"AssertionError number {chr(65+i)} distinct")]
    a = analyze_churn(events, has_progress_artifact=False)
    assert a["likely_looping"] is False  # error signatures keep changing


def test_does_not_flag_when_progress_artifact_present():
    a = analyze_churn(_looping_run(), has_progress_artifact=True)
    assert a["likely_looping"] is False
    assert a["has_progress_artifact"] is True


def test_clean_run_not_flagged():
    events = [edit("a.py"), run_test(), ev("tool_result", "Bash", preview="ok")]
    a = analyze_churn(events, has_progress_artifact=False)
    assert a["likely_looping"] is False and a["churn_score"] < CHURN_MIN_REPEAT
