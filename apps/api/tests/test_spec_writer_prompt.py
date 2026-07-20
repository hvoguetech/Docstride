"""Guard: the spec-writer prompt pins a consistent requirement-ID convention (FR-N / NFR-N),
so drafted specs don't drift between numbered IDs and plain bullets (atlas #302 feedback)."""

from app.services import spec_writer


def test_spec_writer_enforces_requirement_ids():
    sys = spec_writer.SYSTEM
    assert "FR-1" in sys, "functional-requirement numbering (FR-N) must be specified"
    assert "NFR-1" in sys, "non-functional-requirement numbering (NFR-N) must be specified"
    assert "Requirements" in sys
