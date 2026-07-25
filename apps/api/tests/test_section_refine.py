"""Section-scoped refine — rewrite ONE section, splice back, leave the rest untouched (atlas #401)."""

from app.models.document import DocumentRevision


class _Creds:
    api_key = "test-key"
    model = "claude-test"


def _url(owner, repo, doc):
    return f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/sections/refine"


def test_section_refine_replaces_only_target_section(client, db, owner, repo, make_spec_doc, monkeypatch):
    from app.services import ai_stage_resolver
    from app.services import llm as llm_mod

    doc = make_spec_doc()
    rev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    rev.content_text = "# Spec\n\n## Goals\nOld goals.\n\n## Requirements\nFR-1: keep.\n\n## Risks\nR."
    db.flush()

    monkeypatch.setattr(ai_stage_resolver, "effective_creds_for_repository",
                        lambda _db, repository, stage: _Creds())
    seen = {}

    def fake_call(system, user, *, model=None, api_key=None, **kw):
        seen["user"] = user
        return "## Requirements\nFR-1: keep.\nFR-2: added rate limiting."
    monkeypatch.setattr(llm_mod, "call_llm", fake_call)

    r = client.post(_url(owner, repo, doc),
                    json={"section_title": "Requirements", "instruction": "add rate limiting"})
    assert r.status_code == 200, r.text
    content = r.json()["content_text"]

    # The target section was rewritten …
    assert "FR-2: added rate limiting." in content
    # … the writer only saw the ONE section (not the whole doc) …
    assert "Requirements" in seen["user"] and "## Goals" not in seen["user"]
    # … and the other sections are byte-for-byte intact.
    assert "## Goals\nOld goals." in content
    assert "## Risks\nR." in content

    # A new revision was persisted with the spliced content.
    db.refresh(doc)
    latest = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    assert "FR-2: added rate limiting." in latest.content_text


def test_section_refine_unknown_section_404(client, db, owner, repo, make_spec_doc):
    doc = make_spec_doc()
    rev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    rev.content_text = "# Spec\n\n## Goals\nG."
    db.flush()
    r = client.post(_url(owner, repo, doc), json={"section_title": "Nonexistent", "instruction": "x"})
    assert r.status_code == 404
