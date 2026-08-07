"""Guards for the spec-writer drafting prompt. The rubric (voice) is now registry-editable
(key `spec.writer`, overridable per repo/workspace with append-only history), while the format
contract — stable requirement-ID conventions (FR-N/NFR-N/G-N/NG-N/AC-N) and the
`**AC-1** (verifies FR-1): …` shape the #366 structuring reads — is LOCKED in code and always
appended, so an override can tune the voice without breaking downstream structuring/parsing."""

from app.services import prompt_registry, spec_writer


def test_structural_tail_locks_requirement_id_conventions():
    """The locked tail pins the stable IDs + AC traceability, so a rubric edit can't drop them."""
    tail = spec_writer._STRUCTURAL_TAIL
    assert "FR-1" in tail and "NFR-1" in tail, "requirement numbering (FR-N/NFR-N) must be locked"
    assert "G-1" in tail and "NG-1" in tail, "Goals/Non-goals get stable IDs"
    assert "AC-1" in tail, "acceptance criteria get stable IDs"
    assert "verifies FR-1" in tail, "each AC references the requirement it verifies (traceability)"
    assert "requirements" in tail.lower()   # FR/NFR requirement conventions stay in the locked tail
    assert "Output ONLY" in tail, "the output-format contract (markdown only) must be locked"


def test_spec_writer_rubric_is_registry_editable():
    """The drafting rubric is registry-backed (editable on the Prompts page); the code default seeds it."""
    assert spec_writer.PROMPT_KEY == "spec.writer"
    assert "spec.writer" in prompt_registry.DEFAULTS
    rubric = prompt_registry.DEFAULTS["spec.writer"]["system_text"]
    assert "spec writer" in rubric.lower(), "the default rubric names the writer role"
    # The rubric holds only the voice — the ID conventions live in the locked tail, not here.
    assert "AC-1" not in rubric and "FR-1" not in rubric


def test_compose_appends_locked_tail_to_any_rubric():
    """A custom (overridden) rubric still gets the locked structural tail appended verbatim."""
    composed = spec_writer._compose_system("CUSTOM WORKSPACE RUBRIC — be terse.")
    assert composed.startswith("CUSTOM WORKSPACE RUBRIC — be terse.")
    assert "AC-1" in composed and "verifies FR-1" in composed  # locked tail is always present
    # The code default composes to rubric + tail too.
    default_composed = spec_writer._compose_system(prompt_registry.DEFAULTS["spec.writer"]["system_text"])
    assert spec_writer._STRUCTURAL_TAIL in default_composed


def test_compose_injects_per_type_sections():
    """When a document type's structure sections are passed, they're injected into the prompt (in
    order) while the locked tail still applies (atlas #372)."""
    sections = [
        {"key": "purpose", "title": "Purpose", "hint": "why", "required": True},
        {"key": "extras", "title": "Extras", "hint": "", "required": False},
    ]
    composed = spec_writer._compose_system("RUBRIC", sections)
    assert "Structure the document with these sections" in composed
    assert "Purpose" in composed and "Extras" in composed
    assert spec_writer._STRUCTURAL_TAIL in composed
    # No sections → the generic default ordering clause.
    assert spec_writer._DEFAULT_STRUCTURE_CLAUSE in spec_writer._compose_system("RUBRIC")
