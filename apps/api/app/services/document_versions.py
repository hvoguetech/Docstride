"""Snapshot lineage shared by repository and workspace document editors."""
from fastapi import HTTPException
from sqlalchemy import func
from ..models.document import Document, DocumentRevision


def lock_document(db, document):
    # Serializes autosave, publish and discard for a document. Refresh the pointer
    # after waiting for another transaction, instead of using its stale draft id.
    return db.query(Document).filter(Document.id == document.id).populate_existing().with_for_update().one()


def source_number(db, document, requested=None):
    if requested is None:
        source = db.query(DocumentRevision).filter(DocumentRevision.id == document.current_revision_id).first()
    else:
        source = db.query(DocumentRevision).filter(
            DocumentRevision.document_id == document.id,
            DocumentRevision.revision_number == requested,
        ).first()
        if source is None or source.id == document.draft_revision_id:
            raise HTTPException(400, "The source version must be a saved snapshot of this document.")
    return source.revision_number if source else None


def prepare_publish(db, document, draft):
    # A different write path may have published while this draft was open.
    # Allocate at publish time, excluding the working draft itself.
    highest = db.query(func.max(DocumentRevision.revision_number)).filter(
        DocumentRevision.document_id == document.id,
        DocumentRevision.id != draft.id,
    ).scalar()
    draft.revision_number = (highest if highest is not None else 0) + 1
    if draft.base_revision_number is None:
        draft.base_revision_number = source_number(db, document)
    draft.created_at = func.now()
