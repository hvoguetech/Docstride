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

from ..models.document import Document, DocumentRevision, SpecSection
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


def _next_issue_number(db: Session, repository_id) -> int:
    """The next per-repo issue number, atomically allocated (atlas #420)."""
    from .issue_numbering import allocate_issue_number
    return allocate_issue_number(db, repository_id)


def _existing_spec_issue(db: Session, release: Release, document: Document) -> Optional[Issue]:
    """The issue (if any) already created from this doc and attached to this release."""
    return (
        db.query(Issue)
        .join(issue_document_table, issue_document_table.c.issue_id == Issue.id)
        .filter(issue_document_table.c.document_id == document.id,
                Issue.release_id == release.id)
        .first()
    )


def _spec_implementing_issue_ids(db: Session, document: Document) -> set:
    """Issues that implement this spec = its sections' linked issues ∪ any issue linked to the
    doc (its decomposition). This is the same set the coverage/AC-checklist model uses."""
    ids: set = set()
    for (iid,) in (
        db.query(SpecSection.linked_issue_id)
        .filter(SpecSection.document_id == document.id, SpecSection.linked_issue_id.isnot(None))
        .distinct().all()
    ):
        ids.add(iid)
    for row in db.execute(
        issue_document_table.select().with_only_columns(issue_document_table.c.issue_id)
        .where(issue_document_table.c.document_id == document.id)
    ).all():
        ids.add(row[0])
    return ids


def seed_release_from_spec(db: Session, release: Release, document: Document, *,
                           author_id) -> Optional[Issue]:
    """Seed a release from a spec. Links the doc as the release's reference, then puts the spec's
    DECOMPOSED work in scope: every issue implementing the spec (its sections' linked issues ∪
    issues linked to the doc) that isn't already committed to a release is attached. Only when the
    spec has NOT been decomposed yet do we fall back to a single stub "implement this spec" task,
    so release-from-spec on a fresh spec still yields something. Idempotent; caller owns the txn."""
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

    # Preferred path: attach the spec's already-decomposed issues (its real scope). Only the
    # uncommitted ones (release_id IS NULL) — never steal an issue from another release.
    ids = _spec_implementing_issue_ids(db, document)
    if ids:
        issues = db.query(Issue).filter(
            Issue.id.in_(ids), Issue.repository_id == release.repository_id).all()
        attached = 0
        for iss in issues:
            if iss.release_id is None:
                iss.release_id = release.id  # release_added_at stays NULL = seeded baseline
                attached += 1
        logger.info("release %s seeded from spec %s: attached %d of %d implementing issue(s)",
                    release.id, document.id, attached, len(issues))
        return None

    # Fallback (spec not decomposed): one stub issue, idempotent per (release, doc).
    if _existing_spec_issue(db, release, document) is not None:
        return None
    issue = Issue(
        repository_id=release.repository_id,
        number=_next_issue_number(db, release.repository_id),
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
    logger.info("release %s seeded from spec %s: not decomposed — created stub issue #%s",
                release.id, document.id, issue.number)
    return issue


def attach_documents_with_issue(db: Session, release: Release, documents: list, *,
                                author_id, issue_title: Optional[str] = None) -> Optional[Issue]:
    """Attach several documents to ``release`` as references AND create ONE issue that
    represents the whole selection (its body bundles each doc's title + text, and it links
    to every selected doc). Returns the created Issue, or None if ``documents`` is empty.

    Unlike :func:`seed_release_from_spec` (one issue per doc, idempotent), this is the
    multi-select "attach these N docs as one work item" action: each call creates one
    issue for the batch. Doc→release links are still idempotent."""
    documents = [d for d in documents if d is not None]
    if not documents:
        return None

    for doc in documents:
        linked = db.execute(
            release_document_table.select().where(
                release_document_table.c.release_id == release.id,
                release_document_table.c.document_id == doc.id,
            )
        ).first()
        if not linked:
            db.execute(release_document_table.insert().values(
                release_id=release.id, document_id=doc.id))

    if issue_title and issue_title.strip():
        title = issue_title.strip()
    elif len(documents) == 1:
        title = documents[0].title
    else:
        title = f"{documents[0].title} (+{len(documents) - 1} more)"

    parts = [f"Release **{release.name}** — implement the following spec(s):", ""]
    per_doc_limit = max(500, _BODY_LIMIT // len(documents))
    for doc in documents:
        parts.append(f"### {doc.title}")
        text = ""
        if doc.current_revision_id:
            rev = db.get(DocumentRevision, doc.current_revision_id)
            if rev and rev.content_text:
                text = rev.content_text.strip()
        if text:
            clipped = text[:per_doc_limit]
            if len(text) > per_doc_limit:
                clipped += "\n\n… (truncated — see the linked spec)"
            parts.append(clipped)
        parts.append("")

    issue = Issue(
        repository_id=release.repository_id,
        number=_next_issue_number(db, release.repository_id),
        title=title,
        body="\n\n".join(parts).strip(),
        author_id=author_id,
        release_id=release.id,
        created_via="agent",
    )
    db.add(issue)
    db.flush()
    for doc in documents:
        db.execute(issue_document_table.insert().values(
            issue_id=issue.id, document_id=doc.id))
    logger.info("release %s: attached %d doc(s) as issue #%s",
                release.id, len(documents), issue.number)
    return issue
