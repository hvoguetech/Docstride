"""Guard: the spec-writer prompt pins a consistent requirement-ID convention (FR-N / NFR-N),
so drafted specs don't drift between numbered IDs and plain bullets (atlas #302 feedback)."""

from app.services import spec_writer


def test_spec_writer_enforces_requirement_ids():
    sys = spec_writer.SYSTEM
    assert "FR-1" in sys, "functional-requirement numbering (FR-N) must be specified"
    assert "NFR-1" in sys, "non-functional-requirement numbering (NFR-N) must be specified"
    assert "Requirements" in sys


def test_spec_writer_ids_span_all_tracked_sections():
    """Stable IDs + traceability across the tracked sections, not just Requirements."""
    sys = spec_writer.SYSTEM
    assert "G-1" in sys and "NG-1" in sys, "Goals/Non-goals get stable IDs"
    assert "AC-1" in sys, "acceptance criteria get stable IDs"
    assert "verifies FR-1" in sys, "each AC references the requirement it verifies (traceability)"
