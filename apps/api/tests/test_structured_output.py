"""Unit + golden tests for the shared structured-output parser (atlas #259).

``structured_output.extract_json`` is the single source for "LLM text reply → JSON object" used by
spec_planner / spec_structure / spec_scoring (and, soon, repo-grounded generation). The golden cases
pin the realistic LLM-output shapes so the spec workflow's parsing can't silently drift as we evolve
the streaming/JSON logic here in one place.
"""

from app.services.structured_output import extract_json


# --- Realistic shapes (old per-engine parsers + the shared one all agree here) ---

def test_bare_object():
    assert extract_json('{"a": 1, "b": "x"}') == {"a": 1, "b": "x"}


def test_json_fence():
    raw = '```json\n{"epic": {"title": "T"}, "stories": []}\n```'
    assert extract_json(raw) == {"epic": {"title": "T"}, "stories": []}


def test_bare_fence_no_lang():
    assert extract_json('```\n{"k": 1}\n```') == {"k": 1}


def test_prose_wrapped_object():
    assert extract_json('Here is the plan:\n{"k": 2}\nHope that helps.') == {"k": 2}


def test_prose_then_fenced():
    assert extract_json('Sure!\n```json\n{"k": 3}\n```') == {"k": 3}


def test_nested_object():
    raw = '{"a": {"b": {"c": [1, 2, 3]}}, "d": true}'
    assert extract_json(raw) == {"a": {"b": {"c": [1, 2, 3]}}, "d": True}


def test_whitespace_and_newlines():
    assert extract_json('\n\n  {"k": 5}  \n') == {"k": 5}


# --- Not parseable → None (never raises) ---

def test_empty_and_none():
    assert extract_json("") is None
    assert extract_json(None) is None  # type: ignore[arg-type]
    assert extract_json("   ") is None


def test_no_object():
    assert extract_json("no json here") is None
    assert extract_json("just prose, no braces") is None


def test_malformed_json():
    assert extract_json('{"k": }') is None
    assert extract_json('{"k": 1,,}') is None


def test_array_multi_object_is_none():
    # Historical behavior: the outermost {..} grab spans both objects → invalid → None.
    assert extract_json('[{"a": 1}, {"b": 2}]') is None


# --- New contract: tolerant of trailing prose after the object (strictly more permissive) ---

def test_trailing_prose_after_object():
    assert extract_json('{"k": 4} -- done') == {"k": 4}


# --- Golden: the canonical shapes each spec caller relies on ---

def test_golden_planner_decomposition():
    raw = (
        '```json\n'
        '{"epic": {"title": "Auth", "summary": "..."}, '
        '"stories": [{"title": "Login", "acceptance_criteria": []}], '
        '"clarifying_questions": []}\n```'
    )
    out = extract_json(raw)
    assert out is not None
    assert out["epic"]["title"] == "Auth"
    assert out["stories"][0]["title"] == "Login"


def test_golden_scoring_object():
    assert extract_json('{"score": 4, "rationale": "clear"}') == {"score": 4, "rationale": "clear"}
