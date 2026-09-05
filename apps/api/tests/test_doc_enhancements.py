"""Enhancement detection + master merge (atlas #110). Pure functions — no DB.

The behaviour under test is the promise the feature makes: an enhancement that touches an existing
section is IDENTIFIED as such, an additive one is not falsely flagged, and applying either leaves a
single master copy whose sections trace back to the enhancements that authored them.
"""

from app.services import doc_enhancements as de

MASTER = (
    "# Payments Spec\n"
    "Intro paragraph.\n\n"
    "## Overview\n"
    "We take card payments.\n\n"
    "## Requirements\n"
    "- Charge a card\n"
    "- Refund a card\n\n"
    "## Risks\n"
    "Chargebacks.\n"
)


# ── detection: the "is this changing an existing portion?" question ───────────


def test_additive_enhancement_is_not_flagged_as_modifying():
    prop = "## Fraud checks\nScreen every charge over $500."
    r = de.detect_impact(MASTER, prop)
    assert r["kind"] == de.KIND_ADDITIVE
    assert r["added_keys"] == ["fraud checks"]
    assert r["modified_keys"] == []


def test_enhancement_that_rewrites_an_existing_section_is_flagged():
    prop = "## Overview\nWe take card AND wallet payments."
    r = de.detect_impact(MASTER, prop)
    assert r["kind"] == de.KIND_MODIFYING
    assert r["modified_keys"] == ["overview"]
    entry = next(s for s in r["sections"] if s["key"] == "overview")
    assert entry["status"] == de.STATUS_MODIFIED
    # Both sides are carried so a reviewer sees exactly what changes.
    assert "We take card payments." in entry["master_excerpt"]
    assert "wallet" in entry["proposed_excerpt"]


def test_restating_a_section_verbatim_is_a_no_op():
    prop = "## Risks\nChargebacks."
    r = de.detect_impact(MASTER, prop)
    assert r["kind"] == de.KIND_NO_CHANGE
    assert r["touched_keys"] == []
    assert r["sections"][0]["status"] == de.STATUS_UNCHANGED


def test_mixed_enhancement_counts_as_modifying():
    prop = "## Overview\nRewritten.\n\n## Fraud checks\nNew section."
    r = de.detect_impact(MASTER, prop)
    assert r["kind"] == de.KIND_MODIFYING
    assert r["added_keys"] == ["fraud checks"]
    assert r["modified_keys"] == ["overview"]


def test_requested_removal_is_modifying_and_reported():
    r = de.detect_impact(MASTER, "## Fraud checks\nNew.", removed_sections=["risks"])
    assert r["kind"] == de.KIND_MODIFYING
    assert "risks" in r["modified_keys"]
    assert next(s for s in r["sections"] if s["key"] == "risks")["status"] == de.STATUS_REMOVED


def test_removal_wins_over_a_restatement_of_the_same_section():
    r = de.detect_impact(MASTER, "## Risks\nRewritten risks.", removed_sections=["risks"])
    statuses = [s["status"] for s in r["sections"] if s["key"] == "risks"]
    assert statuses == [de.STATUS_REMOVED]


# ── target resolution + normalization ────────────────────────────────────────


def test_resolve_target_accepts_key_heading_or_heading_line():
    assert de.resolve_target(MASTER, "overview") == "overview"
    assert de.resolve_target(MASTER, "Overview") == "overview"
    assert de.resolve_target(MASTER, "## Overview") == "overview"
    assert de.resolve_target(MASTER, "Nonexistent") is None
    assert de.resolve_target(MASTER, None) is None


def test_bare_body_against_a_target_reattaches_the_master_heading():
    md = de.normalize_proposal(
        title="Wallets", proposed_text="We take card AND wallet payments.",
        master_md=MASTER, target_key="overview")
    assert md.startswith("## Overview\n")
    assert de.detect_impact(MASTER, md)["modified_keys"] == ["overview"]


def test_target_body_that_repeats_the_heading_is_not_doubled():
    md = de.normalize_proposal(
        title="Wallets", proposed_text="## Overview\nWallets too.",
        master_md=MASTER, target_key="overview")
    assert md.count("## Overview") == 1


def test_untargeted_bare_body_becomes_a_new_section_titled_after_the_enhancement():
    md = de.normalize_proposal(
        title="Fraud checks", proposed_text="Screen every charge.", master_md=MASTER)
    assert md.startswith("## Fraud checks\n")
    assert de.detect_impact(MASTER, md)["kind"] == de.KIND_ADDITIVE


def test_self_describing_proposal_is_left_alone():
    src = "### Deep section\nbody"
    assert de.normalize_proposal(title="x", proposed_text=src, master_md=MASTER) == src


def test_empty_proposal_normalizes_to_empty():
    assert de.normalize_proposal(title="x", proposed_text="   ", master_md=MASTER) == ""


# ── applying to the master ───────────────────────────────────────────────────


def test_apply_rewrites_in_place_and_keeps_master_order():
    merged = de.apply_to_master(MASTER, "## Overview\nWallets too.")
    headings = [s["heading"] for s in de.split_sections(merged)]
    assert headings == ["Payments Spec", "Overview", "Requirements", "Risks"]
    assert "Wallets too." in merged
    assert "We take card payments." not in merged
    # Untouched sections survive byte-for-byte.
    assert "- Charge a card" in merged and "Chargebacks." in merged


def test_apply_appends_a_new_section_without_reordering():
    merged = de.apply_to_master(MASTER, "## Fraud checks\nScreen charges.")
    headings = [s["heading"] for s in de.split_sections(merged)]
    assert headings == ["Payments Spec", "Overview", "Requirements", "Risks", "Fraud checks"]


def test_apply_places_a_new_section_after_its_proposal_predecessor():
    prop = "## Overview\nRewritten.\n\n## Fraud checks\nNew."
    merged = de.apply_to_master(MASTER, prop)
    headings = [s["heading"] for s in de.split_sections(merged)]
    assert headings == ["Payments Spec", "Overview", "Fraud checks", "Requirements", "Risks"]


def test_apply_drops_requested_removals():
    merged = de.apply_to_master(MASTER, "", removed_sections=["risks"])
    assert "Chargebacks." not in merged
    assert "## Risks" not in merged
    assert "## Overview" in merged


def test_applying_a_no_op_leaves_the_master_unchanged():
    merged = de.apply_to_master(MASTER, "## Risks\nChargebacks.")
    assert de.split_sections(merged) == de.split_sections(MASTER)


# ── drift ────────────────────────────────────────────────────────────────────


def test_drift_detects_a_section_the_master_moved_on_from():
    moved = MASTER.replace("We take card payments.", "Someone else rewrote this.")
    assert de.drifted_keys(MASTER, moved, ["overview"]) == ["overview"]
    assert de.drifted_keys(MASTER, moved, ["risks"]) == []


def test_a_section_the_enhancement_introduces_never_counts_as_drift():
    assert de.drifted_keys(MASTER, MASTER, ["fraud checks"]) == []


def test_drift_flags_a_section_the_master_deleted():
    without = MASTER.replace("## Risks\nChargebacks.\n", "")
    assert de.drifted_keys(MASTER, without, ["risks"]) == ["risks"]


# ── the master copy's links back to its enhancements ─────────────────────────


def test_master_provenance_links_each_section_to_its_enhancement():
    applied = [
        {"id": "1", "ref": "E-1", "title": "Wallets", "keys": ["overview"]},
        {"id": "2", "ref": "E-2", "title": "Fraud", "keys": ["fraud checks"]},
    ]
    merged = de.apply_to_master(MASTER, "## Fraud checks\nScreen charges.")
    prov = de.master_provenance(merged, applied)
    by_key = {s["key"]: s for s in prov["sections"]}
    assert [e["ref"] for e in by_key["overview"]["enhancements"]] == ["E-1"]
    assert [e["ref"] for e in by_key["fraud checks"]["enhancements"]] == ["E-2"]
    assert by_key["requirements"]["enhancements"] == []      # never touched → no link
    assert prov["unanchored"] == []
    assert "keys" not in by_key["overview"]["enhancements"][0]  # keys are the join, not payload


def test_a_pure_removal_authors_nothing_and_links_nowhere():
    """Deleting a section is not authoring one — it must not show up as a dangling link."""
    without = de.apply_to_master(MASTER, "", removed_sections=["risks"])
    prov = de.master_provenance(without, [{"ref": "E-9", "title": "Drop risks", "keys": []}])
    assert prov["unanchored"] == []
    assert all(s["enhancements"] == [] for s in prov["sections"])


def test_master_provenance_reports_an_enhancement_whose_section_is_gone():
    applied = [{"id": "1", "ref": "E-1", "title": "Risk rework", "keys": ["risks"]}]
    without = de.apply_to_master(MASTER, "", removed_sections=["risks"])
    prov = de.master_provenance(without, applied)
    assert [e["ref"] for e in prov["unanchored"]] == ["E-1"]


def test_two_enhancements_on_one_section_both_link_oldest_first():
    applied = [
        {"id": "1", "ref": "E-1", "title": "First", "keys": ["overview"]},
        {"id": "2", "ref": "E-2", "title": "Second", "keys": ["overview"]},
    ]
    prov = de.master_provenance(MASTER, applied)
    overview = next(s for s in prov["sections"] if s["key"] == "overview")
    assert [e["ref"] for e in overview["enhancements"]] == ["E-1", "E-2"]


# ── end-to-end: two enhancements, still exactly one master ───────────────────


def test_sequential_enhancements_converge_on_one_master():
    """The point of the feature: two change requests, no forked versions — one master that carries both."""
    e1 = de.normalize_proposal(title="Wallets", proposed_text="We take card AND wallet payments.",
                               master_md=MASTER, target_key="overview")
    assert de.detect_impact(MASTER, e1)["kind"] == de.KIND_MODIFYING
    after_1 = de.apply_to_master(MASTER, e1)

    e2 = de.normalize_proposal(title="Fraud checks", proposed_text="Screen every charge over $500.",
                               master_md=after_1)
    assert de.detect_impact(after_1, e2)["kind"] == de.KIND_ADDITIVE
    after_2 = de.apply_to_master(after_1, e2)

    assert "wallet payments" in after_2 and "Screen every charge" in after_2
    assert "- Refund a card" in after_2 and "Chargebacks." in after_2
    prov = de.master_provenance(after_2, [
        {"ref": "E-1", "keys": ["overview"]}, {"ref": "E-2", "keys": ["fraud checks"]}])
    assert sum(len(s["enhancements"]) for s in prov["sections"]) == 2
