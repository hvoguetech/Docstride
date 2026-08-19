"""Pure section-level diff + selective-merge logic (atlas: pick-and-choose merge). No DB."""

from app.services import section_merge as sm

# Live vs draft: Overview MODIFIED, Requirements UNCHANGED, Risks REMOVED, Timeline ADDED.
LIVE = "## Overview\nLive overview.\n\n## Requirements\n- A\n- B\n\n## Risks\nLive risks."
DRAFT = "## Overview\nUpdated overview.\n\n## Requirements\n- A\n- B\n\n## Timeline\nNew timeline."


def test_split_sections_basic():
    secs = sm.split_sections(LIVE)
    assert [s["heading"] for s in secs] == ["Overview", "Requirements", "Risks"]
    assert secs[0]["body"].startswith("## Overview")


def test_split_intro_and_duplicate_headings():
    secs = sm.split_sections("intro text\n\n## A\nx\n\n## A\ny")
    assert [s["key"] for s in secs] == ["(intro)", "a", "a#2"]


def test_diff_statuses():
    st = {d["heading"]: d["status"] for d in sm.diff_sections(LIVE, DRAFT)}
    assert st == {"Overview": "modified", "Requirements": "unchanged",
                  "Timeline": "added", "Risks": "removed"}
    assert sm.changed_keys(LIVE, DRAFT) == {"overview", "timeline", "risks"}


def test_accept_all_takes_the_draft_changes():
    merged = sm.merge_sections(LIVE, DRAFT, sm.changed_keys(LIVE, DRAFT))
    assert "Updated overview." in merged and "New timeline." in merged
    assert "Live overview." not in merged and "Live risks." not in merged  # removal accepted


def test_accept_none_reproduces_live_exactly():
    merged = sm.merge_sections(LIVE, DRAFT, set())
    assert "Live overview." in merged and "Live risks." in merged
    assert "Updated overview." not in merged and "New timeline." not in merged
    assert [s["heading"] for s in sm.split_sections(merged)] == ["Overview", "Requirements", "Risks"]


def test_accept_subset_mixes_draft_and_live():
    keys = {d["heading"]: d["key"] for d in sm.diff_sections(LIVE, DRAFT)}
    merged = sm.merge_sections(LIVE, DRAFT, {keys["Overview"], keys["Timeline"]})
    assert "Updated overview." in merged   # accepted modification
    assert "New timeline." in merged       # accepted addition
    assert "Live risks." in merged         # rejected removal → kept
    assert "Live overview." not in merged  # old version replaced


def test_added_section_inserts_after_its_draft_predecessor():
    keys = {d["heading"]: d["key"] for d in sm.diff_sections(LIVE, DRAFT)}
    merged = sm.merge_sections(LIVE, DRAFT, {keys["Timeline"]})
    assert [s["heading"] for s in sm.split_sections(merged)] == \
        ["Overview", "Requirements", "Timeline", "Risks"]
