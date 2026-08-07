"""Spec import/export round-trip — Spec Kit / gstack files ↔ governed sections + ACs (atlas #382).

Pure — no DB. Covers the test-matrix table parser (the gap over the existing body parser), the
combined structure extraction, and the export renderer (bullets vs gstack test-matrix table)."""

from app.services.spec_import import parse_matrix_table, structure_with_matrix, title_from_body
from app.services.spec_export import split_body_sections, render


# ── parse_matrix_table ───────────────────────────────────────────────────────
TABLE = [
    "| Criterion | Category | Test |",
    "|---|---|---|",
    "| The API rejects expired tokens | security | tests/test_auth.py::test_expired |",
    "| Dashboard renders under 300ms | performance | - |",
    "| | | |",
]


def test_matrix_maps_rows_to_acs_with_verification():
    acs = parse_matrix_table(TABLE)
    assert len(acs) == 2  # blank row skipped
    a0, a1 = acs
    assert a0["description"] == "The API rejects expired tokens"
    assert a0["category"] == "security"
    assert a0["verification_method"] == "automated:tests/test_auth.py::test_expired"
    # a '-' test cell → manual (no verification_method)
    assert a1["verification_method"] is None
    assert a1["category"] == "performance"


def test_matrix_defaults_description_to_first_column():
    acs = parse_matrix_table(["| Requirement |", "|---|", "| The system shall log |"])
    assert acs[0]["description"] == "The system shall log"


def test_matrix_needs_two_rows():
    assert parse_matrix_table(["| only header |"]) == []


# ── structure_with_matrix: bullets + table combined ─────────────────────────
BODY = """# My Spec
## Test matrix
| Criterion | Test |
|---|---|
| The system shall reject bad input | tests/x.py::t |

## Acceptance criteria
- The user can sign in.
"""


def test_structure_combines_matrix_and_bullets():
    struct = structure_with_matrix("My Spec", BODY)
    by_title = {s["title"]: s for s in struct["sections"]}
    matrix_acs = by_title["Test matrix"]["acceptance_criteria"]
    assert matrix_acs[0]["verification_method"] == "automated:tests/x.py::t"
    ac_acs = by_title["Acceptance criteria"]["acceptance_criteria"]
    assert any("sign in" in a["description"] for a in ac_acs)


def test_title_from_body():
    assert title_from_body("# Hello\nbody") == "Hello"
    assert title_from_body("no heading here") == "no heading here"


# ── export render ────────────────────────────────────────────────────────────
SECTIONS = [{"title": "Goal", "text": "Ship it."},
            {"title": "Acceptance criteria", "text": "- stale bullet"}]
ACS = [{"ref": "AC-1", "description": "The system shall X", "category": "functional",
        "verification_method": "automated:tests/x.py"},
       {"ref": "AC-2", "description": "It loads fast", "category": "performance",
        "verification_method": None}]


def test_render_spec_kit_bullets_and_regenerates_ac_section():
    out = render("spec-kit-spec", "T", SECTIONS, ACS)
    assert "# T" in out
    assert "## Goal\nShip it." in out
    assert "- **AC-1** The system shall X _(verify: tests/x.py)_" in out
    assert "- **AC-2** It loads fast _(verify: manual)_" in out
    assert "stale bullet" not in out          # body AC section is regenerated, not echoed


def test_render_gstack_as_test_matrix_table():
    out = render("gstack-plan", "T", SECTIONS, ACS)
    assert "## Test matrix" in out
    assert "| Criterion | Category | Verify |" in out
    assert "| The system shall X | functional | tests/x.py |" in out
    assert "| It loads fast | performance | manual |" in out


def test_split_body_sections_skips_h1_title():
    ss = split_body_sections("# Title\n## A\nalpha\n## B\nbeta")
    assert [s["title"] for s in ss] == ["A", "B"]
    assert ss[0]["text"] == "alpha"
