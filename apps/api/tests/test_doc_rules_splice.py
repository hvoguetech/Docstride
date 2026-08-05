"""Section splice/extract for section-scoped Spec Agent proposals (atlas — Spec Agent §3)."""

from app.services.doc_rules import splice_section, extract_section

DOC = """# Title

## Goal
Old goal.

## Data model
- a
- b

## Tests
- t1
"""


def test_replace_existing_section_only_touches_it():
    out = splice_section(DOC, "Data model", "## Data model\nNew content.\n- x")
    assert "New content." in out
    assert "- a" not in out and "- b" not in out   # old section body replaced
    assert "Old goal." in out                       # Goal untouched
    assert "- t1" in out                            # Tests untouched


def test_token_subset_match_finds_functional_requirements():
    doc = "## Functional Requirements\nold\n"
    out = splice_section(doc, "Requirements", "## Functional Requirements\nnew")
    assert "new" in out and "old" not in out


def test_append_when_section_missing():
    out = splice_section(DOC, "Error handling", "## Error handling\nfail modes here")
    assert "## Error handling" in out and "fail modes here" in out
    assert "Old goal." in out and "- t1" in out     # everything existing preserved


def test_extract_section():
    assert "Old goal." in (extract_section(DOC, "Goal") or "")
    assert extract_section(DOC, "Nonexistent Section") is None
