"""Document-structure rule engine (atlas #407). Pure — no DB, no LLM."""

from app.services.document_template import parse_template_md
from app.services.doc_rules import evaluate, eval_rule, body_sections

TEMPLATE = parse_template_md(
    "## Overview <!-- non_empty -->\n"
    "## Requirements <!-- min_items:2 -->\n"
    "### Functional <!-- must_contain:table -->\n"
    "## Metrics <!-- measurable -->\n"
)


def test_all_rules_pass():
    body = (
        "## Overview\nThis feature does X.\n"
        "## Requirements\n- FR-1 a\n- FR-2 b\n"
        "### Functional\n| Case | Test |\n|---|---|\n| a | t |\n"
        "## Metrics\np95 < 300ms\n"
    )
    assert evaluate(TEMPLATE, body) == []


def test_violations_are_reported_per_rule():
    body = (
        "## Overview\n"
        "## Requirements\n- only one\n"
        "### Functional\nno table here\n"
        "## Metrics\nno number\n"
    )
    found = {(f["title"], f["rule"]) for f in evaluate(TEMPLATE, body)}
    assert ("Overview", "non_empty") in found
    assert ("Requirements", "min_items:2") in found
    assert ("Functional", "must_contain:table") in found
    assert ("Metrics", "measurable") in found


def test_eval_rule_units():
    assert eval_rule("non_empty", "x")[0] is True
    assert eval_rule("non_empty", "   ")[0] is False
    assert eval_rule("min_items:2", "- a\n- b")[0] is True
    assert eval_rule("min_items:3", "- a")[0] is False
    assert eval_rule("must_contain:code", "```py\nx\n```")[0] is True
    assert eval_rule("must_contain:link", "see [x](http://y)")[0] is True
    assert eval_rule("must_contain:table", "| a | b |\n|---|---|\n| 1 | 2 |")[0] is True
    assert eval_rule("measurable", "under 300ms")[0] is True
    assert eval_rule("measurable", "fast")[0] is False


def test_rule_on_missing_section_is_not_reported():
    # presence is the section report's job — a rule on an absent section is skipped, not a violation
    tmpl = parse_template_md("## Ghost <!-- min_items:5 -->")
    assert evaluate(tmpl, "## Something else\n- a\n") == []


def test_skipped_rules_are_not_evaluated_here():
    # ac / ears / quality belong to S3 / the LLM — the engine leaves them alone
    tmpl = parse_template_md("## Reqs <!-- ears, ac -->")
    assert evaluate(tmpl, "## Reqs\nUsers can log in.\n") == []


def test_required_subsection_presence_enforced():
    tmpl = parse_template_md("## Requirements\n### Functional\n### Non-functional <!-- optional -->")
    # required subsection 'Functional' missing under a present parent → violation
    found = {(f["title"], f["rule"]) for f in evaluate(tmpl, "## Requirements\n### Non-functional\nx")}
    assert ("Functional", "required") in found
    # optional subsection missing → no violation
    ok = evaluate(tmpl, "## Requirements\n### Functional\ny")
    assert all(f["title"] != "Non-functional" for f in ok)


def test_top_level_presence_not_reported_and_no_orphan_subsection_spam():
    tmpl = parse_template_md("## Requirements\n### Functional")
    f = evaluate(tmpl, "## Something else\n")
    # top-level 'Requirements' missing is NOT reported (owned by the section report / #372 badge)…
    assert all(x["title"] != "Requirements" for x in f)
    # …and its subsections aren't flagged when the parent is absent (no spam)
    assert all(x["title"] != "Functional" for x in f)


def test_body_sections_splits_by_heading():
    b = body_sections("## A\nalpha\n### B\nbeta\n## C\ngamma")
    assert b["a"] == "alpha" and b["b"] == "beta" and b["c"] == "gamma"
