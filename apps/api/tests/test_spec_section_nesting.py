"""Nested spec-section extraction — parse_body_to_tree (atlas #410). Pure — no DB."""

from app.services.spec_body_parse import parse_body_to_tree, parse_body_to_structure


def test_tree_nests_subsections_by_heading_level():
    body = (
        "## Parent\nintro\n"
        "### Child\nAC: child criterion\n"
        "## Sibling\nAC: sibling criterion\n"
    )
    tree = parse_body_to_tree("t", body)["sections"]
    assert [n["title"] for n in tree] == ["Parent", "Sibling"]
    parent = tree[0]
    assert parent["level"] == 2 and parent["acceptance_criteria"] == []  # no DIRECT ac
    child = parent["children"][0]
    assert child["title"] == "Child" and child["level"] == 3
    assert len(child["acceptance_criteria"]) == 1
    assert len(tree[1]["acceptance_criteria"]) == 1


def test_ac_heading_bullets_become_acs():
    tree = parse_body_to_tree("t", "## Acceptance criteria\n- one\n- two\n")["sections"]
    assert len(tree[0]["acceptance_criteria"]) == 2


def test_deeper_nesting_chain():
    body = "## A\n### B\n#### C\nAC: deep\n"
    tree = parse_body_to_tree("t", body)["sections"]
    assert tree[0]["title"] == "A"
    b = tree[0]["children"][0]
    assert b["title"] == "B" and b["level"] == 3
    c = b["children"][0]
    assert c["title"] == "C" and c["level"] == 4 and len(c["acceptance_criteria"]) == 1


def test_flat_parser_unchanged_backcompat():
    # parse_body_to_structure stays FLAT (no children/level) so its other consumers are unaffected.
    flat = parse_body_to_structure("t", "## Goal\nAC: log every login\n")["sections"]
    assert flat and flat[0]["title"] == "Goal"
    assert "children" not in flat[0] and "level" not in flat[0]


def test_tree_and_flat_detect_the_same_acs_at_top_level():
    # both parsers share the AC-detection regexes → same top-level ACs (tree just adds nesting)
    body = "## Acceptance criteria\n- the user can log in\n- the session persists\n"
    flat_n = len(parse_body_to_structure("t", body)["sections"][0]["acceptance_criteria"])
    tree_n = len(parse_body_to_tree("t", body)["sections"][0]["acceptance_criteria"])
    assert flat_n == tree_n == 2
