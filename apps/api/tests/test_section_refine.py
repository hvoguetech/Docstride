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


def test_section_refine_preview_does_not_write(client, db, owner, repo, make_spec_doc, monkeypatch):
    """preview=True returns the proposed whole-doc body (section spliced) for a diff + Apply gate —
    and does NOT persist a revision (the chat applies it explicitly)."""
    from app.services import ai_stage_resolver
    from app.services import llm as llm_mod

    doc = make_spec_doc()
    rev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    rev.content_text = "# Spec\n\n## Goals\nOld goals.\n\n## Requirements\nFR-1: keep."
    db.flush()
    start_rev_id = doc.current_revision_id

    monkeypatch.setattr(ai_stage_resolver, "effective_creds_for_repository",
                        lambda _db, repository, stage: _Creds())
    monkeypatch.setattr(llm_mod, "call_llm",
                        lambda system, user, **kw: "## Requirements\nFR-1: keep.\nFR-2: added rate limiting.")

    r = client.post(_url(owner, repo, doc),
                    json={"section_title": "Requirements", "instruction": "add rate limiting",
                          "preview": True})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["preview"] is True and body["section"] == "Requirements"
    # Proposed body carries the change + preserves the untouched section; current_body is the original.
    assert "FR-2: added rate limiting." in body["proposed_body"]
    assert "## Goals\nOld goals." in body["proposed_body"]
    assert "FR-2" not in body["current_body"]

    # No revision was written — the spec is unchanged until the human applies.
    db.refresh(doc)
    assert doc.current_revision_id == start_rev_id


def test_section_refine_unknown_section_404(client, db, owner, repo, make_spec_doc):
    doc = make_spec_doc()
    rev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    rev.content_text = "# Spec\n\n## Goals\nG."
    db.flush()
    r = client.post(_url(owner, repo, doc), json={"section_title": "Nonexistent", "instruction": "x"})
    assert r.status_code == 404
