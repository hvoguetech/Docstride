"""Nested Document Type structure + rule-annotation parsing (atlas #406). Pure — no DB."""

from app.services.document_template import parse_template_md, _parse_rules

BODY = """\
## Goal
What this achieves.
## Requirements (EARS) <!-- required, ears -->
### Functional <!-- ac, min_items:2 -->
The functional requirements.
### Non-functional <!-- optional, measurable -->
The NFRs.
## Risks <!-- optional -->
"""


def test_nesting_by_heading_level():
    t = parse_template_md(BODY)
    assert [n["title"] for n in t] == ["Goal", "Requirements (EARS)", "Risks"]
    req = t[1]
    assert [c["title"] for c in req["children"]] == ["Functional", "Non-functional"]
    # deeper levels nest under the nearest shallower node
    assert req["children"][0]["level"] == 3 and req["level"] == 2


def test_rules_parsed_per_node():
    t = parse_template_md(BODY)
    assert "ears" in t[1]["rules"]
    fx = t[1]["children"][0]
    assert "ac" in fx["rules"] and "min_items:2" in fx["rules"]
    assert "measurable" in t[1]["children"][1]["rules"]


def test_required_and_optional_flags():
    t = parse_template_md(BODY)
    assert t[0]["required"] is True                       # default
    assert t[2]["required"] is False                      # <!-- optional -->
    assert t[1]["children"][0]["required"] is True        # <!-- ac ... --> (no optional)
    assert t[1]["children"][1]["required"] is False       # <!-- optional, measurable -->


def test_hint_is_first_prose_line():
    t = parse_template_md(BODY)
    assert t[0]["hint"] == "What this achieves."
    assert t[1]["children"][0]["hint"] == "The functional requirements."


def test_flat_template_stays_flat_backcompat():
    t = parse_template_md("## A\nhint a\n## B <!-- optional -->\nhint b")
    assert len(t) == 2
    assert t[0]["children"] == [] and t[1]["children"] == []
    assert t[0]["required"] is True and t[1]["required"] is False


def test_parse_rules_helper():
    rules, opt, req = _parse_rules("<!-- required, ears, min_items:3 -->")
    assert opt is False and req is True
    assert set(rules) == {"ears", "min_items:3"}
    rules, opt, req = _parse_rules("plain heading, no comment")
    assert rules == [] and opt is False and req is False


def test_required_wins_over_optional_when_both_present():
    t = parse_template_md("## X <!-- optional, required -->")
    assert t[0]["required"] is True
