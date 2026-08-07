"""EARS requirement-syntax lint (atlas #381). Pure — no DB, no LLM."""

from app.services.ears import (
    classify_requirement, suggest_shape, validate_requirements, extract_requirements_block,
)


# ── classify_requirement: the five valid shapes ─────────────────────────────
def test_classify_each_valid_shape():
    assert classify_requirement("The system shall log every rejected login.") == "ubiquitous"
    assert classify_requirement("When a user submits the form, the system shall validate it.") == "event"
    assert classify_requirement("While a migration is running, the system shall reject new writes.") == "state"
    assert classify_requirement("If the token is expired, then the system shall return HTTP 401.") == "unwanted"
    assert classify_requirement("Where GPS is available, the system shall record coordinates.") == "optional"


def test_classify_rejects_non_ears():
    assert classify_requirement("The system should probably log errors.") is None   # 'should', no 'shall'
    assert classify_requirement("Users can reset their password.") is None
    assert classify_requirement("Fast performance is important.") is None
    assert classify_requirement("") is None


# ── suggest_shape: leading keyword → closest shape ──────────────────────────
def test_suggest_shape_by_keyword():
    assert suggest_shape("When x happens do y") == "event"
    assert suggest_shape("While busy, do y") == "state"
    assert suggest_shape("If bad then y") == "unwanted"
    assert suggest_shape("Where feature, y") == "optional"
    assert suggest_shape("Users can log in") == "ubiquitous"


# ── validate_requirements ────────────────────────────────────────────────────
BLOCK = """\
Some intro prose that is not a requirement.
- The system shall reject non-allowlisted email domains.
- When a payment fails, the system shall notify the user within 5 seconds.
- Users can view their order history.
1. The API shall respond within 300 ms at 50 rps.
"""


def test_validate_flags_only_candidates_and_marks_ears():
    findings = validate_requirements(BLOCK)
    # the intro prose (no bullet, no 'shall') is skipped; 4 candidate lines remain
    assert len(findings) == 4
    by_text = {f["text"]: f for f in findings}
    assert by_text["The system shall reject non-allowlisted email domains."]["ok"] is True
    assert by_text["When a payment fails, the system shall notify the user within 5 seconds."]["shape"] == "event"
    bad = by_text["Users can view their order history."]
    assert bad["ok"] is False and "ubiquitous" in bad["message"]


def test_validate_empty():
    assert validate_requirements("") == []


# ── extract_requirements_block ───────────────────────────────────────────────
DOC = """\
## Goal
Do the thing.

## Requirements (EARS)
- The system shall do X.
- When Y, the system shall do Z.

## Acceptance criteria
- AC-1 ...
"""


def test_extract_requirements_block():
    block = extract_requirements_block(DOC)
    assert "The system shall do X." in block
    assert "When Y, the system shall do Z." in block
    assert "AC-1" not in block          # stops at the next heading
    assert "Do the thing." not in block  # doesn't leak the prior section


def test_extract_matches_plain_requirements_heading():
    doc = "## Requirements\n- The system shall foo.\n## Next\nx"
    assert "The system shall foo." in extract_requirements_block(doc)
