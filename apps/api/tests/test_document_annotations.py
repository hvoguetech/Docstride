"""Document annotations (atlas #540) — model + span-scoped issue link round-trip.

Confirms the document_annotations table + issue_documents.annotation_id FK persist and that a
highlight-scoped link (annotation_id set) coexists with today's whole-doc link (annotation_id NULL)."""

from sqlalchemy import text

from app.models.document import Document, DocumentRevision, DocumentAnnotation
from app.models.reference import issue_document_table


def _doc_with_revision(db, repo, owner):
    doc = Document(repository_id=repo.id, title="Spec", author_id=owner.id)
    db.add(doc)
    db.flush()
    rev = DocumentRevision(
        document_id=doc.id, revision_number=1, editor_id=owner.id, title="Spec",
        content_json={"type": "doc", "format": "markdown", "source": "The OAuth token refresh logic is here."},
        content_html="<p>The OAuth token refresh logic is here.</p>",
        content_text="The OAuth token refresh logic is here.",
    )
    db.add(rev)
    db.flush()
    doc.current_revision_id = rev.id
    db.flush()
    return doc, rev


def test_annotation_persists_with_text_quote_anchor(db, repo, owner):
    doc, rev = _doc_with_revision(db, repo, owner)
    ann = DocumentAnnotation(
        document_id=doc.id, revision_id=rev.id,
        from_pos=4, to_pos=29, quoted_text="OAuth token refresh logic",
        prefix="The ", suffix=" is here.", created_by_id=owner.id,
    )
    db.add(ann)
    db.flush()
    got = db.query(DocumentAnnotation).filter(DocumentAnnotation.id == ann.id).first()
    assert got is not None
    assert got.status == "active"           # server_default
    assert got.quoted_text == "OAuth token refresh logic"
    assert got.from_pos == 4 and got.to_pos == 29


def test_span_scoped_issue_link_and_whole_doc_link_coexist(db, repo, owner, make_issue):
    doc, rev = _doc_with_revision(db, repo, owner)
    ann = DocumentAnnotation(
        document_id=doc.id, revision_id=rev.id, from_pos=4, to_pos=29,
        quoted_text="OAuth token refresh logic", created_by_id=owner.id,
    )
    db.add(ann)
    db.flush()

    span_issue = make_issue()
    whole_issue = make_issue()
    # Span-scoped link → annotation_id set.
    db.execute(issue_document_table.insert().values(
        issue_id=span_issue.id, document_id=doc.id, annotation_id=ann.id))
    # Whole-doc link → annotation_id NULL (today's semantics, unchanged).
    db.execute(issue_document_table.insert().values(
        issue_id=whole_issue.id, document_id=doc.id))
    db.flush()

    rows = db.execute(
        issue_document_table.select().where(issue_document_table.c.document_id == doc.id)
    ).fetchall()
    by_issue = {r.issue_id: r.annotation_id for r in rows}
    assert by_issue[span_issue.id] == ann.id
    assert by_issue[whole_issue.id] is None


def test_annotation_cascades_on_document_delete(db, repo, owner):
    doc, rev = _doc_with_revision(db, repo, owner)
    ann = DocumentAnnotation(
        document_id=doc.id, revision_id=rev.id, from_pos=0, to_pos=3,
        quoted_text="The", created_by_id=owner.id,
    )
    db.add(ann)
    db.flush()
    aid = ann.id
    # Raw delete so the DB's ondelete=CASCADE fires directly (an ORM delete would drag in every
    # relationship). document_annotations.document_id → documents ON DELETE CASCADE.
    db.execute(text("DELETE FROM documents WHERE id = :id"), {"id": str(doc.id)})
    db.expire_all()
    assert db.query(DocumentAnnotation).filter(DocumentAnnotation.id == aid).first() is None
