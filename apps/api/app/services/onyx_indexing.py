"""Index a workspace's documents/specs into its per-workspace Onyx project.

One Onyx "project" (document set) per workspace, named after the workspace. A
document belongs to a workspace either directly (``Document.workspace_id``) or via
its repository (``Document.repository.workspace``). Only *retrievable* units are
indexed: active status, and not raw ``transcript`` exhaust.

All functions are no-ops when Onyx is disabled, so callers can fire-and-forget.
"""

from __future__ import annotations

import logging
import re
from typing import Optional

from sqlalchemy.orm import Session

from ..models.document import Document, DocumentRevision
from ..models.repository import Repository
from ..models.workspace import Workspace
from . import onyx

logger = logging.getLogger(__name__)

# context_type values excluded from the KB (raw session exhaust — see ContextType).
_SKIP_TYPES = {"transcript"}


def _enum_value(v) -> Optional[str]:
    return getattr(v, "value", v)


def workspace_for_document(db: Session, doc: Document) -> Optional[Workspace]:
    """The workspace a document belongs to — direct, else via its repository."""
    if doc.workspace_id:
        return db.query(Workspace).filter(Workspace.id == doc.workspace_id).first()
    if doc.repository_id:
        repo = db.query(Repository).filter(Repository.id == doc.repository_id).first()
        if repo and repo.workspace_id:
            return db.query(Workspace).filter(Workspace.id == repo.workspace_id).first()
    return None


def _strip_html(html: str) -> str:
    return re.sub(r"<[^>]+>", " ", html or "").strip()


def _document_text(db: Session, doc: Document) -> str:
    """Plain-text body from the document's current revision (falls back to HTML strip)."""
    if not doc.current_revision_id:
        return ""
    rev = (db.query(DocumentRevision)
           .filter(DocumentRevision.id == doc.current_revision_id).first())
    if rev is None:
        return ""
    return (rev.content_text or "").strip() or _strip_html(rev.content_html)


def _is_indexable(doc: Document) -> bool:
    if _enum_value(doc.context_status) != "active":
        return False
    if _enum_value(doc.context_type) in _SKIP_TYPES:
        return False
    return True


def index_one(db: Session, document_id) -> dict:
    """Index a single document into its workspace's Onyx project. Idempotent (upsert
    in Onyx by doc id). Returns a small status dict; never raises for skip conditions."""
    if not onyx.is_enabled():
        return {"skipped": True, "reason": "onyx disabled"}
    doc = db.query(Document).filter(Document.id == document_id).first()
    if doc is None:
        return {"skipped": True, "reason": "document missing"}
    if not _is_indexable(doc):
        return {"skipped": True, "reason": "not indexable (status/type)"}
    ws = workspace_for_document(db, doc)
    if ws is None:
        return {"skipped": True, "reason": "no workspace"}
    text = _document_text(db, doc)
    if not text:
        return {"skipped": True, "reason": "no content"}
    onyx.ensure_project(onyx.workspace_project_name(ws))
    ok = onyx.index_document(
        ws, doc_id=f"doc-{doc.id}", title=doc.title, text=text,
        extra_metadata={
            "document_id": str(doc.id),
            "context_type": _enum_value(doc.context_type),
            "readiness": doc.readiness,
            "repository_id": str(doc.repository_id) if doc.repository_id else None,
        },
    )
    return {"indexed": ok, "workspace": ws.slug, "document_id": str(doc.id)}


def _workspace_documents(db: Session, ws: Workspace):
    """All documents in a workspace — directly scoped, plus those in its repositories."""
    repo_ids = [r.id for r in db.query(Repository.id)
                .filter(Repository.workspace_id == ws.id).all()]
    q = db.query(Document).filter(
        (Document.workspace_id == ws.id)
        | (Document.repository_id.in_(repo_ids) if repo_ids else False)
    )
    return q.all()


def index_workspace(db: Session, workspace_id) -> dict:
    """Ensure the workspace's Onyx project exists and (re)index all its documents.
    Runs synchronously; returns counts. No-op (counts zero) when Onyx is disabled."""
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if ws is None:
        return {"skipped": True, "reason": "workspace missing"}
    result = {"workspace": ws.slug, "project": onyx.workspace_project_name(ws),
              "enabled": onyx.is_enabled(), "total": 0, "indexed": 0, "skipped": 0}
    if not onyx.is_enabled():
        return result
    onyx.ensure_project(onyx.workspace_project_name(ws), description=ws.description)
    for doc in _workspace_documents(db, ws):
        result["total"] += 1
        if not _is_indexable(doc):
            result["skipped"] += 1
            continue
        text = _document_text(db, doc)
        if not text:
            result["skipped"] += 1
            continue
        ok = onyx.index_document(
            ws, doc_id=f"doc-{doc.id}", title=doc.title, text=text,
            extra_metadata={
                "document_id": str(doc.id),
                "context_type": _enum_value(doc.context_type),
                "readiness": doc.readiness,
                "repository_id": str(doc.repository_id) if doc.repository_id else None,
            },
        )
        result["indexed"] += 1 if ok else 0
        result["skipped"] += 0 if ok else 1
    return result
