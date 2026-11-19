"""Review inbox: ``open_comments`` counts the open threads that block approval — not replies, not
resolved threads, not threads left on an older version (same rule as the Comments panel + the gate)."""
from __future__ import annotations

from app.models.document import DocumentComment, DocumentReview, ReviewStatus
from app.services import comment_threads


def _comment(db, doc, author, body, *, parent=None, resolved=False, rev=1):
    c = DocumentComment(document_id=doc.id, author_id=author.id, body=body, resolved=resolved,
                        revision_number=rev, parent_comment_id=parent.id if parent else None)
    db.add(c)
    db.flush()
    return c


def test_review_queue_counts_open_threads_only(client, db, owner, make_spec_doc):
    doc = make_spec_doc(readiness="in_review")
    db.add(DocumentReview(document_id=doc.id, reviewer_id=owner.id, requested_by_id=owner.id,
                          status=ReviewStatus.PENDING, revision_number=1))
    open_root = _comment(db, doc, owner, "open thread")
    _comment(db, doc, owner, "reply 1", parent=open_root)
    _comment(db, doc, owner, "reply 2", parent=open_root)
    _comment(db, doc, owner, "resolved thread", resolved=True)
    _comment(db, doc, owner, "left on an older version", rev=0)
    legacy = _comment(db, doc, owner, "no version recorded")
    legacy.revision_number = None
    db.flush()

    rows = client.get("/api/v1/reviews").json()["reviews"]
    row = next(r for r in rows if r["document_id"] == str(doc.id))
    assert row["open_comments"] == 2  # the open thread + the unversioned one
    assert row["open_comments"] == comment_threads.open_thread_count(db, doc)


def test_open_thread_counts_matches_single_doc_rule(db, owner, make_spec_doc):
    a, b, empty = make_spec_doc(), make_spec_doc(), make_spec_doc()
    root = _comment(db, a, owner, "a1")
    _comment(db, a, owner, "a1 reply", parent=root)
    _comment(db, a, owner, "a2")
    _comment(db, b, owner, "b old", rev=0)
    _comment(db, b, owner, "b now")
    counts = comment_threads.open_thread_counts(db, {a.id, b.id, empty.id})
    assert counts == {a.id: 2, b.id: 1}
    for d in (a, b, empty):
        assert counts.get(d.id, 0) == comment_threads.open_thread_count(db, d)
    assert comment_threads.open_thread_counts(db, []) == {}
