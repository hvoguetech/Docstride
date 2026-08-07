"""Architecture Decision Record (ADR) document type — canonical structure + registration.

The category row is seeded by migration 0090; here we assert the code-side contract (the type
is registered and its structure template resolves), which holds without touching the DB."""

from app.models.document_category import BUILTIN_CATEGORIES
from app.services import document_template


def test_adr_is_a_registered_builtin_type():
    by_slug = {slug: name for slug, name, *_ in BUILTIN_CATEGORIES}
    assert by_slug.get("adr") == "Architecture Decision Record"


def test_adr_template_is_the_canonical_structure():
    slug, sections = document_template.resolve_sections(None, "adr", None)
    assert slug == "adr"
    titles = [s["title"] for s in sections]
    assert titles == ["Status", "Context", "Decision", "Consequences", "Alternatives Considered"]
    # Status/Context/Decision/Consequences are the required core; Alternatives is optional.
    required = {s["title"] for s in sections if s.get("required")}
    assert {"Status", "Context", "Decision", "Consequences"} <= required
