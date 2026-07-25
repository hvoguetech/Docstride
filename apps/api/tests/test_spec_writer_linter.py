"""Structure linter + auto-repair for template-driven generation (atlas #372)."""

from app.models.agent_trace import AgentRun
from app.models.document import DocumentRevision


class _Creds:
    api_key = "test-key"
    model = "claude-test"


def test_missing_sections_detects_gaps_with_fuzzy_heading_match():
    """A section is present when its title tokens are a subset of some heading's — so 'Requirements'
    matches a 'Functional Requirements' heading; a genuinely absent section is flagged."""
    from app.services.spec_writer import _missing_sections

    draft = "# Spec\n\n## Goals\nx\n\n## Functional Requirements\ny"
    secs = [{"title": "Goals"}, {"title": "Requirements"}, {"title": "Risks"}]
    missing = [m["title"] for m in _missing_sections(draft, secs)]
    assert missing == ["Risks"]  # Goals exact; Requirements ⊆ 'Functional Requirements'; Risks absent


def test_missing_sections_ignores_optional():
    """Optional template sections (required=False) never count as missing — only required ones gate."""
    from app.services.spec_writer import _missing_sections

    draft = "# Spec\n\n## Goals\nx"
    secs = [
        {"title": "Goals", "required": True},
        {"title": "Requirements", "required": True},  # required + absent → flagged
        {"title": "Risks", "required": False},         # optional + absent → NOT flagged
    ]
    missing = [m["title"] for m in _missing_sections(draft, secs)]
    assert missing == ["Requirements"]


def test_spec_writer_auto_repairs_missing_template_sections(db, owner, make_spec_doc, monkeypatch):
    """A draft missing a required template section is auto-repaired: the writer is re-prompted and the
    PERSISTED body is the repaired (conforming) one — not the incomplete first draft."""
    from app.services import chunking, document_template, run_engine, run_stream, spec_writer  # noqa: F401
    from app.services import llm as llm_mod

    doc = make_spec_doc()
    monkeypatch.setattr("app.services.ai_stage_resolver.effective_creds_for_repository",
                        lambda _db, repository, stage: _Creds())
    monkeypatch.setattr(chunking, "reindex_document", lambda _db, d: None)
    monkeypatch.setattr(run_stream, "publish", lambda *a, **k: None)
    # This document type requires Goals, Requirements, AND Risks.
    monkeypatch.setattr(
        document_template, "resolve_sections",
        lambda _db, slug, repo: ("t", [{"title": "Goals"}, {"title": "Requirements"}, {"title": "Risks"}]))

    # The first pass drops "Risks"; the repair pass adds it.
    draft = "# Spec\n\n## Goals\nG.\n\n## Requirements\nR."
    repaired = draft + "\n\n## Risks\nNone."
    monkeypatch.setattr(llm_mod, "stream_llm",
                        lambda system, user, *, model=None, api_key=None, on_delta=None, **kw: draft)
    repair_calls = []

    def fake_call(system, user, *, model=None, api_key=None, **kw):
        repair_calls.append(user)
        return repaired
    monkeypatch.setattr(llm_mod, "call_llm", fake_call)

    run = AgentRun(status="running", runtime="spec_writer", repository_id=doc.repository_id,
                   agent_user_id=owner.id,
                   engine_input={"document_id": str(doc.id), "prompt": "An idea"})
    db.add(run); db.flush()

    outcome = run_engine.resolve_engine("spec_writer").execute(db, run)
    assert outcome.status == "completed"
    assert repair_calls and "Risks" in repair_calls[0]  # repair invoked + told which section is missing

    db.refresh(doc)
    rev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    assert "## Risks" in rev.content_text  # persisted body is the repaired, conforming one


def test_structure_lint_endpoint_reports_missing_sections(client, db, owner, repo, make_spec_doc, monkeypatch):
    """The readiness-badge endpoint lints the CURRENT revision against the type's template."""
    from app.services import document_template

    doc = make_spec_doc()
    rev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    rev.content_text = "# Spec\n\n## Goals\nG."   # has Goals, missing Risks
    db.flush()
    monkeypatch.setattr(document_template, "resolve_sections",
                        lambda _db, slug, r: ("t", [{"title": "Goals"}, {"title": "Risks"}]))

    r = client.get(f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/structure-lint")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["checked"] is True
    assert body["conforms"] is False
    assert body["missing"] == ["Risks"]


def test_structure_lint_endpoint_unchecked_without_template(client, db, owner, repo, make_spec_doc, monkeypatch):
    """No structure template for the type → nothing to conform to → checked=false (badge hides)."""
    from app.services import document_template

    doc = make_spec_doc()
    monkeypatch.setattr(document_template, "resolve_sections", lambda _db, slug, r: ("generic", []))
    r = client.get(f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/structure-lint")
    assert r.status_code == 200, r.text
    assert r.json()["checked"] is False
