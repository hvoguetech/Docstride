"""Unified document-structure conformance engine (atlas #407/#408). Pure — no DB, no LLM."""

from app.services.document_template import parse_template_md
from app.services.doc_rules import conformance, eval_rule, body_sections

TEMPLATE = parse_template_md(
    "## Overview <!-- non_empty -->\n"
    "## Requirements <!-- min_items:2 -->\n"
    "### Functional <!-- must_contain:table -->\n"
    "## Metrics <!-- measurable -->\n"
)


def test_all_rules_pass_and_conforms():
    body = (
        "## Overview\nThis feature does X.\n"
        "## Requirements\n- FR-1 a\n- FR-2 b\n"
        "### Functional\n| Case | Test |\n|---|---|\n| a | t |\n"
        "## Metrics\np95 < 300ms\n"
    )
    c = conformance(TEMPLATE, body)
    assert c["rule_violations"] == [] and c["missing"] == [] and c["conforms"] is True


def test_violations_reported_per_rule():
    body = (
        "## Overview\nsomething\n"
        "## Requirements\n- only one\n"
        "### Functional\nno table here\n"
        "## Metrics\nno number\n"
    )
    v = {(f["title"], f["rule"]) for f in conformance(TEMPLATE, body)["rule_violations"]}
    assert ("Requirements", "min_items:2") in v
    assert ("Functional", "must_contain:table") in v
    assert ("Metrics", "measurable") in v


def test_token_subset_presence_and_content_match():
    # 'Requirements' (template) matches a 'Functional Requirements' heading AND reads its content,
    # so min_items sees the bullets there (no false 'missing'/empty).
    body = "## Overview\nx\n## Functional Requirements\n- a\n- b\n## Metrics\n5ms\n"
    c = conformance(parse_template_md("## Requirements <!-- min_items:2 -->"), body)
    assert c["missing"] == [] and c["rule_violations"] == []


def test_top_level_missing_now_reported():
    # unification: the engine owns ALL-level presence, so a missing top-level required section shows
    c = conformance(parse_template_md("## Goal\n## Risks <!-- optional -->"), "## Something\n")
    titles = {m["title"] for m in c["missing"]}
    assert "Goal" in titles and "Risks" not in titles       # optional not flagged
    assert c["conforms"] is False


def test_required_subsection_presence_and_no_orphan_spam():
    # distinct (non-overlapping) subsection titles — the shared token-subset matcher treats a title
    # as present when its tokens ⊆ a heading's, so avoid subset-y names like Functional/Non-functional.
    tmpl = parse_template_md("## Requirements\n### Data model\n### Notes <!-- optional -->")
    miss = {m["title"] for m in conformance(tmpl, "## Requirements\n### Notes\nx")["missing"]}
    assert "Data model" in miss and "Notes" not in miss
    # parent absent → its subsections are not spammed as missing (only the parent is)
    miss2 = {m["title"] for m in conformance(tmpl, "## Elsewhere\n")["missing"]}
    assert "Data model" not in miss2


def test_issues_combines_missing_and_violations():
    c = conformance(parse_template_md("## Overview <!-- non_empty -->\n## Extra"), "## Overview\n")
    joined = " | ".join(c["issues"])
    assert "Missing: Extra" in joined
    assert "Overview" in joined  # non_empty violation on the present-but-empty Overview


def test_eval_rule_units():
    assert eval_rule("non_empty", "x")[0] is True
    assert eval_rule("non_empty", "   ")[0] is False
    assert eval_rule("min_items:2", "- a\n- b")[0] is True
    assert eval_rule("min_items:3", "- a")[0] is False
    assert eval_rule("must_contain:code", "```py\nx\n```")[0] is True
    assert eval_rule("must_contain:table", "| a | b |\n|---|---|\n| 1 | 2 |")[0] is True
    assert eval_rule("measurable", "under 300ms")[0] is True
    assert eval_rule("measurable", "fast")[0] is False


def test_skipped_rules_not_evaluated_here():
    c = conformance(parse_template_md("## Reqs <!-- ears, ac -->"), "## Reqs\nUsers can log in.\n")
    assert c["rule_violations"] == []


def test_body_sections_splits_by_heading():
    b = body_sections("## A\nalpha\n### B\nbeta\n## C\ngamma")
    assert b["a"] == "alpha" and b["b"] == "beta" and b["c"] == "gamma"


def test_duplicate_stable_ids_flagged():
    """A stable ID defined on more than one body line is an integrity violation (atlas #263) —
    catches duplicate acceptance criteria (and duplicate FR/NFR/G) that a rewrite can introduce."""
    from app.services.doc_rules import duplicate_id_findings
    body = "\n".join([
        "## Requirements",
        "**FR-1**: The system shall log in.",
        "## Acceptance Criteria",
        "**AC-1** (verifies FR-1): Given creds When submit Then session.",
        "**AC-2** (verifies FR-1): Given bad creds When submit Then error.",
        "**AC-1** (verifies FR-1): Given creds When submit Then session.",  # duplicate AC-1
    ])
    finds = duplicate_id_findings(body)
    ids = {f["title"] for f in finds}
    assert ids == {"AC-1"}                        # only the repeated id
    assert all(f["rule"] == "duplicate_id" for f in finds)
    # Cross-references ("verifies FR-1") must NOT count FR-1 as duplicated.
    assert "FR-1" not in ids


def test_conformance_reports_duplicate_ids_and_fails():
    """Duplicate IDs flow into the conformance result → conforms False + an issue string, so the
    readiness badge surfaces it."""
    tmpl = parse_template_md("## Acceptance Criteria <!-- non_empty -->\n")
    body = "## Acceptance Criteria\n**AC-1**: a\n**AC-1**: a\n"
    res = conformance(tmpl, body)
    assert res["conforms"] is False
    assert any(v.get("rule") == "duplicate_id" for v in res["rule_violations"])
    assert any("AC-1" in s for s in res["issues"])


def test_dangling_reference_flagged():
    from app.services.doc_rules import dangling_ref_findings
    body = "\n".join([
        "## Requirements", "**FR-1**: Log in.",
        "## Acceptance Criteria",
        "**AC-1** (verifies FR-1): ok",
        "**AC-2** (verifies FR-9): points at a requirement that doesn't exist",
    ])
    finds = dangling_ref_findings(body)
    assert [f["title"] for f in finds] == ["FR-9"]
    assert finds[0]["rule"] == "dangling_ref"


def test_orphan_requirement_flagged_only_when_verifies_convention_used():
    from app.services.doc_rules import orphan_requirement_findings
    body = "\n".join([
        "## Requirements", "**FR-1**: a", "**FR-2**: b",
        "## Acceptance Criteria", "**AC-1** (verifies FR-1): ok",  # FR-2 has none
    ])
    finds = orphan_requirement_findings(body)
    assert [f["title"] for f in finds] == ["FR-2"]
    assert finds[0]["rule"] == "orphan_requirement"
    # A spec that doesn't use the 'verifies' convention at all is NOT spammed.
    assert orphan_requirement_findings("## Requirements\n**FR-1**: a\n**FR-2**: b\n") == []


def test_unresolved_markers_rolled_up():
    from app.services.doc_rules import unresolved_marker_findings
    body = "## Requirements\n- FR-1 TBD\n- decide later (TODO)\n- ??? open\n"
    finds = unresolved_marker_findings(body)
    assert len(finds) == 1 and finds[0]["rule"] == "unresolved_marker"
    assert "3 placeholder" in finds[0]["message"]
    assert unresolved_marker_findings("nothing to flag here") == []


def test_integrity_findings_aggregates_and_conformance_fails():
    from app.services.doc_rules import integrity_findings
    body = "\n".join([
        "## Acceptance Criteria",
        "**AC-1** (verifies FR-1): x", "**AC-1** (verifies FR-1): x",  # dup id
        "**AC-2** (verifies FR-9): y",                                  # dangling FR-9
    ])
    rules = {f["rule"] for f in integrity_findings(body)}
    assert {"duplicate_id", "dangling_ref"} <= rules
