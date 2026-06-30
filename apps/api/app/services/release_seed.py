"""Seed a release from a spec document.

Creating a release "from a spec" turns the spec into ONE tracked issue (title + body
seeded from the doc), attaches that issue to the release as its scope, and links the
document to the release as its reference (doc → release pointer). The issue is the unit
of work a release ships; the doc stays attached for readers.

Idempotent per (release, document): re-seeding the same spec into the same release does
not create a second issue or a duplicate doc link.
"""

from __future__ import annotations

import logging
from typing import Optional

from sqlalchemy.orm import Session

from ..models.document import Document, DocumentRevision
from ..models.issue import Issue
from ..models.release import Release
from ..models.reference import issue_document_table, release_document_table

logger = logging.getLogger(__name__)

# How much of the spec body to inline into the issue description before pointing at the doc.
_BODY_LIMIT = 4000


def _seed_body(db: Session, document: Document) -> str:
    """Issue body seeded from the spec's current revision text (truncated), with a header."""
    text = ""
    if document.current_revision_id:
        rev = db.get(DocumentRevision, document.current_revision_id)
        if rev and rev.content_text:
            text = rev.content_text.strip()
    header = f"Implement the spec **{document.title}**."
    if not text:
        return header
    body = text[:_BODY_LIMIT]
    if len(text) > _BODY_LIMIT:
        body += "\n\n… (truncated — see the linked spec for the full text)"
    return f"{header}\n\n---\n\n{body}"


def _existing_spec_issue(db: Session, release: Release, document: Document) -> Optional[Issue]:
    """The issue (if any) already created from this doc and attached to this release."""
    return (
        db.query(Issue)
        .join(issue_document_table, issue_document_table.c.issue_id == Issue.id)
        .filter(issue_document_table.c.document_id == document.id,
                Issue.release_id == release.id)
        .first()
    )


def seed_release_from_spec(db: Session, release: Release, document: Document, *,
                           author_id) -> Optional[Issue]:
    """Create one issue from ``document``, attach it to ``release``, and link the doc as
    the release's reference. Returns the created Issue, or None if this spec was already
    seeded into this release (idempotent). Does NOT commit — the caller owns the txn."""
    # Link the document to the release as its reference (idempotent).
    linked = db.execute(
        release_document_table.select().where(
            release_document_table.c.release_id == release.id,
            release_document_table.c.document_id == document.id,
        )
    ).first()
    if not linked:
        db.execute(release_document_table.insert().values(
            release_id=release.id, document_id=document.id))

    # One issue per (release, doc): don't duplicate on re-seed.
    if _existing_spec_issue(db, release, document) is not None:
        return None

    max_number = (
        db.query(Issue.number)
        .filter(Issue.repository_id == release.repository_id)
        .order_by(Issue.number.desc())
        .first()
    )
    next_number = (max_number[0] if max_number else 0) + 1

    issue = Issue(
        repository_id=release.repository_id,
        number=next_number,
        title=document.title,
        body=_seed_body(db, document),
        author_id=author_id,
        release_id=release.id,
        created_via="agent",   # created by the release-from-spec action, not typed by hand
    )
    db.add(issue)
    db.flush()  # need issue.id for the doc link
    db.execute(issue_document_table.insert().values(
        issue_id=issue.id, document_id=document.id))
    logger.info("release %s seeded from spec %s: created issue #%s",
                release.id, document.id, issue.number)
    return issue
