"""Document-type structure templates + registry (atlas #372).

The linter's rubric is now sourced per document type from the document_template registry:
a DB template (repo → workspace → platform) wins, else a code default for the type.
"""
import uuid

from app.services import document_template as dt
from app.services import spec_structure
from app.models.document_template import DocumentTemplate
from app.models.workspace import Workspace


def test_parse_template_md_sections_required_and_hint():
    body = (
        "# Title (H1 ignored)\n"
        "## Goal\n"
        "What this achieves.\n\n"
        "## Risks <!-- optional -->\n"
        "Known risks.\n\n"
        "## Rollout\n"
        "<!-- optional -->\n"
        "How it ships.\n"
    )
    secs = dt.parse_template_md(body)
    assert [s["title"] for s in secs] == ["Goal", "Risks", "Rollout"]
    assert secs[0]["key"] == "goal" and secs[0]["required"] is True
    assert secs[0]["hint"] == "What this achieves."
    assert secs[1]["required"] is False           # optional marker in the heading
    assert secs[2]["required"] is False           # optional marker in the body


def test_resolve_sections_code_defaults_per_type():
    slug, secs = dt.resolve_sections(None, "backend-dev")
    assert slug == "backend-dev" and len(secs) == 13
    slug, secs = dt.resolve_sections(None, "product-spec")   # every built-in type has its own
    assert slug == "product-spec"
    assert {s["key"] for s in secs} >= {"goal", "requirements", "acceptance_criteria"}
    slug, secs = dt.resolve_sections(None, "totally-unknown")
    assert slug == "default" and len(secs) >= 4


def test_resolve_sections_db_template_overrides_code_default(db, repo):
    db.add(DocumentTemplate(
        category_slug="product-spec", scope="platform",
        body_md="## Only Section\nhint",
        sections=[{"key": "only", "title": "Only Section", "hint": "h", "required": True}],
    ))
    db.flush()
    slug, secs = dt.resolve_sections(db, "product-spec")
    assert slug == "product-spec" and [s["key"] for s in secs] == ["only"]


def test_resolve_sections_scope_precedence(db, repo):
    ws = Workspace(name="W", slug=f"w-{uuid.uuid4().hex[:6]}", owner_id=repo.owner_id)
    db.add(ws); db.flush()
    repo.workspace_id = ws.id; db.flush()
    db.add_all([
        DocumentTemplate(category_slug="design-doc", scope="platform",
                         sections=[{"key": "p", "title": "P", "hint": "", "required": True}]),
        DocumentTemplate(category_slug="design-doc", scope="workspace", workspace_id=ws.id,
                         sections=[{"key": "w", "title": "W", "hint": "", "required": True}]),
        DocumentTemplate(category_slug="design-doc", scope="repo", repository_id=repo.id,
                         sections=[{"key": "r", "title": "R", "hint": "", "required": True}]),
    ])
    db.flush()
    _, secs = dt.resolve_sections(db, "design-doc", repository=repo)     # repo wins
    assert [s["key"] for s in secs] == ["r"]
    _, secs = dt.resolve_sections(db, "design-doc", workspace=ws)        # workspace wins (no repo)
    assert [s["key"] for s in secs] == ["w"]


def test_get_rubric_delegates_to_registry(db, repo):
    slug, rubric = spec_structure.get_rubric("backend-dev")
    assert slug == "backend-dev" and len(rubric) == 13
    db.add(DocumentTemplate(category_slug="architecture", scope="platform",
                            sections=[{"key": "x", "title": "X", "hint": "", "required": True}]))
    db.flush()
    slug, rubric = spec_structure.get_rubric("architecture", db=db)      # DB template flows through
    assert [e["key"] for e in rubric] == ["x"]
