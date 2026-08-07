"""SDD format-conformance templates + categories (atlas #380).

Pure — no DB. Guards that each external SDD format resolves to the right required structure via
`resolve_sections` (code defaults), that the AC-bearing formats require their requirement + AC
sections while plan-family formats are structure-only, and that the categories are registered.
"""

from app.services.document_template import resolve_sections, parse_template_md, CODE_DEFAULT_TEMPLATES
from app.models.document_category import BUILTIN_CATEGORIES

SDD_SLUGS = ["spec-kit-spec", "spec-kit-plan", "spec-kit-tasks", "gstack-plan", "ears-prd"]


def _sections(slug):
    used, secs = resolve_sections(None, slug)
    assert used == slug, f"{slug} should resolve to its own template, got {used}"
    return {s["key"]: s for s in secs}


def test_all_sdd_categories_registered():
    slugs = {s for s, *_ in BUILTIN_CATEGORIES}
    for s in SDD_SLUGS:
        assert s in slugs, f"{s} missing from BUILTIN_CATEGORIES"
        assert s in CODE_DEFAULT_TEMPLATES, f"{s} missing a code-default template"


def test_spec_kit_spec_requires_requirements_and_acs():
    secs = _sections("spec-kit-spec")
    assert secs["functional_requirements"]["required"] is True
    assert secs["acceptance_criteria"]["required"] is True
    # narrative/support sections don't gate
    assert secs["overview"]["required"] is False
    assert secs["out_of_scope"]["required"] is False


def test_ears_prd_requires_ears_and_acs():
    secs = _sections("ears-prd")
    # the section the EARS linter (#381) targets must exist and be required
    assert "requirements_ears" in secs
    assert secs["requirements_ears"]["required"] is True
    assert secs["acceptance_criteria"]["required"] is True
    assert secs["risks_open_questions"]["required"] is False


def test_spec_kit_tasks_structure_only():
    secs = _sections("spec-kit-tasks")
    assert set(secs) == {"tasks", "parallelizable", "definition_of_done"}
    assert secs["tasks"]["required"] is True
    assert secs["parallelizable"]["required"] is False
    # no acceptance_criteria section — tasks are not an AC-bearing spec
    assert "acceptance_criteria" not in secs


def test_gstack_plan_has_test_matrix():
    secs = _sections("gstack-plan")
    assert secs["test_matrix"]["required"] is True
    assert secs["design_review"]["required"] is False


def test_keys_match_parsed_titles():
    """The code-default keys equal slug(title) — so a DB template authored from the same headings
    (and the importer) produce the same section keys."""
    for slug in SDD_SLUGS:
        _used, secs = resolve_sections(None, slug)
        # rebuild a markdown body from titles and re-parse; keys must round-trip
        body = "\n".join(f"## {s['title']}\n{s['hint']}" for s in secs)
        parsed_keys = [p["key"] for p in parse_template_md(body)]
        assert parsed_keys == [s["key"] for s in secs], f"{slug} keys don't round-trip: {parsed_keys}"
