"""Section-level publish endpoint (atlas: pick-and-choose merge) — the draft's section diff and a
selective merge into the live spec, through the workspace-scoped API."""

from app.models.document import Document, DocumentRevision, ContextType

LIVE = "# Spec\n\n## Overview\nLive overview.\n\n## Requirements\n- A\n- B\n\n## Risks\nLive risks."
DRAFT = "# Spec\n\n## Overview\nUpdated overview.\n\n## Requirements\n- A\n- B\n\n## Timeline\nNew timeline."


def _mk_doc_with_draft(db, ws, owner, live: str, draft: str) -> Document:
    doc = Document(workspace_id=ws.id, title="Spec", author_id=owner.id,
                   authored_by_type="human", context_type=ContextType.durable_knowledge)
    db.add(doc)
    db.flush()

    def _rev(n, text, summary):
        r = DocumentRevision(document_id=doc.id, revision_number=n, editor_id=owner.id, title="Spec",
                             content_json={"type": "doc", "format": "markdown", "source": text},
                             content_html="", content_text=text, summary=summary)
        db.add(r)
        db.flush()
        return r

    doc.current_revision_id = _rev(1, live, "live").id
    doc.draft_revision_id = _rev(2, draft, "draft").id
    db.commit()
    return doc


def test_section_diff_then_selective_merge(client, owner, support_ws, db):
    slug = support_ws.slug
    doc = _mk_doc_with_draft(db, support_ws, owner, LIVE, DRAFT)

    d = client.get(f"/api/v1/workspaces/{slug}/documents/{doc.id}/draft/section-diff").json()
    assert d["has_draft"] is True
    st = {s["heading"]: s["status"] for s in d["sections"]}
    assert st["Overview"] == "modified"
    assert st["Requirements"] == "unchanged"
    assert st["Timeline"] == "added"
    assert st["Risks"] == "removed"

    # Accept the Overview edit + the new Timeline; REJECT the Risks removal.
    keys = {s["heading"]: s["key"] for s in d["sections"]}
    r = client.post(f"/api/v1/workspaces/{slug}/documents/{doc.id}/publish-sections",
                    json={"accepted": [keys["Overview"], keys["Timeline"]]})
    assert r.status_code == 200, r.text

    db.refresh(doc)
    body = db.query(DocumentRevision).filter(
        DocumentRevision.id == doc.current_revision_id).first().content_text
    assert "Updated overview." in body   # accepted modification
    assert "New timeline." in body       # accepted addition
    assert "Live risks." in body         # rejected removal → kept
    assert "Live overview." not in body  # old version replaced
    assert doc.draft_revision_id is None  # draft consumed


def test_publish_sections_without_a_draft_is_400(client, owner, support_ws, db):
    slug = support_ws.slug
    doc = Document(workspace_id=support_ws.id, title="Spec", author_id=owner.id,
                   authored_by_type="human", context_type=ContextType.durable_knowledge)
    db.add(doc)
    db.flush()
    rev = DocumentRevision(document_id=doc.id, revision_number=1, editor_id=owner.id, title="Spec",
                           content_json={"type": "doc", "format": "markdown", "source": LIVE},
                           content_html="", content_text=LIVE, summary="live")
    db.add(rev)
    db.flush()
    doc.current_revision_id = rev.id
    db.commit()

    assert client.get(f"/api/v1/workspaces/{slug}/documents/{doc.id}/draft/section-diff"
                      ).json() == {"has_draft": False, "sections": []}
    r = client.post(f"/api/v1/workspaces/{slug}/documents/{doc.id}/publish-sections", json={"accepted": []})
    assert r.status_code == 400
